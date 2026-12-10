/**
 * His machine on his track: the build controls (server/machine.py, docs/worklog/machine-1.md).
 *
 * Before a launch on his track a tray at the bottom of the page holds his pieces. The player:
 *
 * - clicks a piece in the tray: it follows the pointer, green where it may stand, red where not;
 * - clicks the track: the piece stands there (a press and a drag still pan the view);
 * - drags a placed piece: it moves; a drop on the tray (or a right click on it) takes it back;
 * - drags the round handle at the tip of a piece's arrow: the piece turns (only pieces that aim);
 * - presses Escape or right-clicks: the held piece goes back to the tray;
 * - drags a piece's red plug onto another piece: a wire. When the first piece goes off, a spark runs
 *   along the wire and fires the second one. The same drag a second time cuts the wire.
 *
 * Each piece shows a push arrow: what it will do to him. A piece he owns none of has "Shop" on its
 * tile: a click opens its shelf. Near the page's left or right edge a held piece scrolls the view
 * along the track. The strip in the tray is the whole track: a click on it takes the view there.
 *
 * The tray is interface: it has names and counts. Nothing here writes text over the play space.
 */

import { MACHINE_FALLBACK, canSend, clampTurn, isDeck, lengthText, pieceAt, plugAt, ridersOf, spotFor, trayModel, turnHandle, turnOf, wireOk, wirePoint, wiresOf } from "./machine_logic.js";
import { MACHINE_ICONS } from "./machine_icons.js";

const CSS = `
.mc-tray{position:fixed;left:16px;right:16px;bottom:14px;z-index:8;display:flex;flex-direction:column;gap:7px;padding:9px 12px 11px;max-width:1180px;margin:0 auto;
  border-radius:16px;background:var(--rg-paper,#fbf1da);color:var(--rg-ink,#2b211c);box-shadow:var(--rg-shadow,0 10px 30px rgba(0,0,0,.3));
  font:600 13px/1.2 var(--rg-font,system-ui,sans-serif);user-select:none;-webkit-user-select:none}
.mc-tray[hidden]{display:none}
.mc-head{display:flex;align-items:center;gap:12px}
.mc-title{font-weight:800;font-size:14px}
.mc-len{font-weight:700;font-size:12px;color:var(--rg-dim,#78685a)}
.mc-hint{margin-left:auto;font-weight:600;font-size:12px;color:var(--rg-dim,#78685a)}
.mc-map{position:relative;height:14px;border-radius:7px;background:var(--rg-paper2,#f2e4c5);box-shadow:inset 0 0 0 1px var(--rg-line,rgba(43,33,28,.14));cursor:pointer}
.mc-map i{position:absolute;top:3px;width:4px;height:8px;margin-left:-2px;border-radius:2px;background:var(--rg-ink3,#57463b)}
.mc-map i.air{top:1px;height:5px;background:#2f7fd6}
.mc-map b{position:absolute;top:0;bottom:0;border-radius:7px;background:rgba(246,185,59,.35);box-shadow:inset 0 0 0 1.5px var(--rg-gold2,#c98613);pointer-events:none}
.mc-map em{position:absolute;top:-1px;width:3px;height:16px;margin-left:-1px;background:#e2433a;border-radius:2px;pointer-events:none}
.mc-map s{position:absolute;top:2px;width:10px;height:10px;margin-left:-5px;border-radius:50%;box-shadow:inset 0 0 0 2px var(--rg-ink,#2b211c);background:rgba(255,244,220,.8);pointer-events:none}
.mc-tiles{display:flex;gap:7px;overflow-x:auto;padding-bottom:2px}
.mc-tile{position:relative;flex:0 0 auto;display:flex;flex-direction:column;align-items:center;gap:2px;width:92px;padding:7px 5px 6px;border:0;border-radius:12px;
  background:var(--rg-paper2,#f2e4c5);color:inherit;font:inherit;cursor:pointer;box-shadow:inset 0 0 0 1px var(--rg-line,rgba(43,33,28,.14))}
.mc-tile:hover:not(:disabled){background:#fff8e6}
.mc-tile.held{background:var(--rg-ink,#2b211c);color:var(--rg-chalk,#fff4dc)}
.mc-tile:disabled{opacity:.45;cursor:default}
.mc-tile.shop svg{filter:grayscale(.8);opacity:.5}
.mc-tile.shop .mc-left{padding:2px 6px;border-radius:999px;background:var(--rg-ink,#2b211c);color:var(--rg-gold,#f6b93b);font-size:11px}
.mc-tile.strange:not(.shop){box-shadow:inset 0 0 0 2px #8b5cf6}
.mc-tile.more{width:64px;justify-content:center}
.mc-tile.more b{font-size:20px;font-weight:800}
.mc-tile svg{width:48px;height:34px}
.mc-name{font-weight:800;font-size:12.5px;white-space:nowrap}
.mc-does{font-weight:600;font-size:10.5px;color:var(--rg-dim,#78685a);text-align:center;min-height:2.4em}
.mc-tile.held .mc-does{color:var(--rg-mute,#cfbd9d)}
.mc-left{position:absolute;top:5px;right:7px;font-weight:800;font-size:12px}
.mc-mk{position:absolute;top:5px;left:7px;display:flex;gap:2px}
.mc-mk i{width:7px;height:7px;border-radius:50%;background:var(--rg-gold,#f6b93b);box-shadow:inset 0 0 0 1.5px var(--rg-gold2,#c98613)}
.mc-tray.ff-small{max-width:600px}
.mc-tray.drop{box-shadow:0 0 0 3px var(--rg-gold,#f6b93b),var(--rg-shadow,0 10px 30px rgba(0,0,0,.3))}
`;

const EDGE_PX = 70; // a held piece this near the page's edge scrolls the view
const EDGE_SPEED = 1.1; // the view's widths a second at the edge

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

/**
 * ``ctx``: {send(cmd), world(ev) -> [x, y] world point under the pointer, rigX(), rigY(), view:
 * MachineView, sound(kind), openShop(key), pan(dxPx), viewSpan() -> [x0, x1] world metres in view,
 * lookAt(worldX), canvas}.
 */
export class Machine {
  constructor(ctx) {
    this.ctx = ctx;
    this.hello = MACHINE_FALLBACK;
    this.scene = null; // SCENE.range.machine
    this.phase = "off";
    this.course = "";
    this.held = null; // {key, a} from the tray; {key, a, id, x0, h0} a placed piece that moves; {turn: id, key, a0} a turn
    this.spot = null; // {x, h, ok}
    this.pointerId = null;
    this.pending = new Map(); // id -> {x, h, a, t}: a change sent, not yet in a scene
    this.shown = false;
    this.lastEv = null;
    this.hoverId = -1;
    // The first five (client/src/first_five.js): {only, hide, focus, shop, hint: {key, x}} or null
    this.guide = null;
    if (!document.getElementById("machine-css")) {
      const st = document.createElement("style");
      st.id = "machine-css";
      st.textContent = CSS;
      document.head.appendChild(st);
    }
    this.tray = el("div", "mc-tray");
    this.tray.id = "range-machine";
    this.tray.hidden = true;
    const head = el("div", "mc-head");
    head.append(el("span", "mc-title", "Your machine"));
    this.len = el("span", "mc-len", "");
    head.append(this.len);
    this.hint = el("span", "mc-hint", "");
    head.append(this.hint);
    this.map = el("div", "mc-map");
    this.map.title = "Your track: click to look there";
    this.tiles = el("div", "mc-tiles");
    this.tray.append(head, this.map, this.tiles);
    document.body.appendChild(this.tray);
    this.tray.addEventListener("pointerdown", (ev) => ev.stopPropagation());
    this.tray.addEventListener("contextmenu", (ev) => ev.preventDefault());
    this.map.addEventListener("pointerdown", (ev) => {
      ev.stopPropagation();
      const r = this.map.getBoundingClientRect();
      const f = Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width)));
      this.ctx.lookAt?.(this.ctx.rigX() + f * this.trackLen());
    });
  }

  setHello(h) {
    if (h && h.order && h.pieces) this.hello = h;
    this.ctx.view.setHello(this.hello);
    this.render();
  }

  /** The scene's machine on his track (null off the track), the phase and the course. */
  sync(scene, phase) {
    this.scene = scene || null;
    this.phase = phase;
    const now = performance.now();
    for (const [id, p] of this.pending) {
      const q = (scene?.pieces || []).find((r) => r.id === id);
      if (!q || (Math.abs(q.x - p.x) < 1e-3 && Math.abs(q.h - p.h) < 1e-3 && Math.abs(q.a - p.a) < 0.05) || p.t < now - 1500) this.pending.delete(id);
    }
    if (phase !== "room" && this.held) this.cancel();
    this.render();
    this.draw();
  }

  get active() {
    return this.phase === "room" && Boolean(this.scene);
  }

  trackLen() {
    return Number(this.scene?.length) || 60;
  }

  model() {
    const m = trayModel(this.hello, this._sceneNow());
    const g = this.guide;
    if (!g) return m;
    // The first five: only the pieces that he meets now, and no Shop tiles before the Shop comes
    let tiles = m.tiles;
    if (Array.isArray(g.only)) tiles = tiles.filter((t) => g.only.includes(t.key) && !t.shop);
    if (Array.isArray(g.hide)) tiles = tiles.filter((t) => !g.hide.includes(t.key));
    if (!g.shop) tiles = tiles.filter((t) => !t.shop);
    return { ...m, tiles, more: g.shop && !Array.isArray(g.only) ? m.more : 0 };
  }

  /** The first five's guide of the tray (first_five.js FirstFive.tray, with the hint's spot), or null. */
  setGuide(g) {
    const key = JSON.stringify(g);
    if (key === this._guideKey) return;
    this._guideKey = key;
    this.guide = g;
    this.tray.classList.toggle("ff-small", Boolean(g && Array.isArray(g.only))); // a few tiles: a small tray
    this._tilesKey = "";
    this.render();
    this.draw();
  }

  /** The hint's spot on his track: the nearest free spot to its x, or null. */
  _hintSpot() {
    const h = this.guide?.hint;
    const sc = this._sceneNow();
    if (!h || !sc || this.guide?.focus !== h.key) return null;
    for (const dx of [0, 0.5, -0.5, 1, -1, 1.5, 2, 2.5, 3, 4]) {
      const sp = spotFor(this.hello, sc, h.key, h.x + dx, 0);
      if (sp?.ok) return { key: h.key, x: sp.x, h: sp.h, a: clampTurn(this.hello, h.key, null) };
    }
    return null;
  }

  /** The scene with the changes that the server has not answered yet. */
  _sceneNow(skip = -1) {
    const s = this.scene;
    if (!s) return null;
    const pieces = (s.pieces || []).filter((p) => p.id !== skip).map((p) => (this.pending.has(p.id) ? { ...p, ...this.pending.get(p.id) } : p));
    return { ...s, pieces };
  }

  render() {
    const show = this.active && this.shown;
    this.tray.hidden = !show;
    if (!show) return;
    const m = this.model();
    this.len.textContent = `Track ${lengthText(m.length)}`;
    const anyLeft = m.tiles.some((t) => t.left > 0);
    const s = this.scene;
    const full = Number(s?.trace?.end) > 0.75 * m.length && Number(s?.track) < (this.hello.track?.length || 8) - 1;
    const deck = this.held && isDeck(this.hello, this.held.key);
    const sNow = this._sceneNow();
    const wires = wiresOf(this.hello, sNow?.pieces || []).length;
    const plugs = (sNow?.pieces || []).filter((p) => canSend(this.hello, p.key)).length;
    const focus = this.guide?.focus || "";
    const focusName = focus ? this.hello.pieces?.[focus]?.name || "" : "";
    this.hint.textContent = focus && this.held?.key === focus && this.held.id == null && this.held.turn == null && this._hintSpot()
      ? "Click the gold ghost on the track to put it there"
      : focus && !this.held
        ? `Click the ${focusName}`
        : this.held?.wire != null
      ? this.wireTarget?.ok
        ? this.wireTarget.cut
          ? "Let go to cut this wire"
          : "Let go to wire them: when the first goes off, the spark fires this one"
        : "Drag the wire onto another piece"
      : this.held
      ? this.held.turn != null
        ? "Drag to aim it"
        : this.held.id != null
          ? deck
            ? "Drag up or down for its height · Drop it on the tray to take it back"
            : "Drop it on the tray to take it back"
          : deck
            ? "Click to put it down · Up or down for its height · Esc to cancel"
            : "Click the track to put it down · Esc to cancel"
      : full
        ? "He flies past your track · More track in the Shop"
        : plugs >= 2 && wires === 0
          ? "Drag a red plug onto another piece: a wire. A wired piece waits for its spark"
        : anyLeft
          ? "Pick a piece, put it on the track · Drag the gold dot to aim"
          : m.placed
            ? "Drag a piece to move it · Right-click to take it back"
            : "Buy pieces in the Shop";
    this._renderMap(m);
    const keys = `${m.more}|${focus}|` + m.tiles.map((t) => `${t.key}:${t.left}:${t.count}:${t.mk}:${t.shop}:${this.held?.key === t.key && this.held.id == null && this.held.turn == null}`).join("|");
    if (keys === this._tilesKey) return;
    this._tilesKey = keys;
    this.tiles.textContent = "";
    for (const t of m.tiles) {
      const b = el("button", "mc-tile");
      b.type = "button";
      b.id = `btn-piece-${t.key}`;
      b.dataset.piece = t.key;
      const held = this.held?.key === t.key && this.held.id == null && this.held.turn == null;
      b.disabled = !t.shop && t.left <= 0 && !held;
      if (held) b.classList.add("held");
      else if (t.key === focus) b.classList.add("ff-pulse"); // the first five: the piece to take now
      if (t.strange) b.classList.add("strange");
      if (t.shop) {
        b.classList.add("shop");
        b.title = `${t.name}: in the Shop`;
      } else b.title = `${t.name}: ${t.does}`;
      const icon = el("span");
      icon.innerHTML = MACHINE_ICONS[t.key] || "";
      const mk = el("span", "mc-mk");
      for (let i = 0; i < t.mk; i++) mk.append(el("i"));
      b.append(mk, icon, el("span", "mc-name", t.name), el("span", "mc-does", t.does), el("span", "mc-left", t.shop ? "Shop" : `×${t.left}`));
      b.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (t.shop) {
          if (this.held) this.cancel();
          this.ctx.openShop?.(`m_${t.key}`);
          return;
        }
        this.pick(t.key);
      });
      this.tiles.append(b);
    }
    if (m.more > 0) {
      // More pieces wait in the Shop: one small tile opens the Machine shelves
      const b = el("button", "mc-tile more");
      b.type = "button";
      b.id = "btn-piece-more";
      b.title = `${m.more} more pieces in the Shop`;
      b.append(el("b", "", `+${m.more}`), el("span", "mc-does", "in the Shop"));
      b.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (this.held) this.cancel();
        this.ctx.openShop?.("m_track");
      });
      this.tiles.append(b);
    }
  }

  _renderMap() {
    const len = this.trackLen();
    const s = this._sceneNow();
    const span = this.ctx.viewSpan?.() || null;
    const rx = this.ctx.rigX();
    const land = Number(s?.trace?.land);
    const key = `${len}|${(s?.pieces || []).map((p) => `${p.key}:${p.x}`).join(",")}|${span ? span.map((v) => Math.round(v - rx)).join(",") : ""}|${this.ctx.best?.() || 0}|${land}`;
    if (key === this._mapKey) return;
    this._mapKey = key;
    this.map.textContent = "";
    const pct = (x) => `${Math.max(0, Math.min(100, (100 * x) / len)).toFixed(2)}%`;
    if (span) {
      const b = el("b");
      const a0 = Math.max(0, span[0] - rx);
      const a1 = Math.min(len, span[1] - rx);
      b.style.left = pct(a0);
      b.style.width = `${Math.max(1.5, (100 * Math.max(0, a1 - a0)) / len).toFixed(2)}%`;
      this.map.append(b);
    }
    for (const p of s?.pieces || []) {
      const i = el("i", this.hello.pieces?.[p.key]?.where === "air" ? "air" : "");
      i.style.left = pct(p.x);
      this.map.append(i);
    }
    if (Number.isFinite(land) && land > 0 && land <= len) {
      const e = el("s");
      e.style.left = pct(land);
      e.title = "Where he first came down last time";
      this.map.append(e);
    }
    const best = Number(this.ctx.best?.()) || 0;
    if (best > 0 && best <= len) {
      const e = el("em");
      e.style.left = pct(best);
      e.title = `Your best: ${lengthText(best)}`;
      this.map.append(e);
    }
  }

  setShown(on) {
    if (this.shown === on) return;
    this.shown = on;
    if (!on && this.held) this.cancel();
    this.render();
    this.draw();
  }

  pick(key) {
    if (!this.active) return;
    if (this.held && this.held.id == null && this.held.turn == null && this.held.key === key) {
      this.cancel();
      return;
    }
    const t = this.model().tiles.find((q) => q.key === key);
    if (!t || t.left <= 0) return;
    this.held = { key, a: clampTurn(this.hello, key, null) };
    this.spot = null;
    // The first five: the view eases to the gold ghost of this piece (the player's click moves it)
    const hs = this._hintSpot();
    if (hs && hs.key === key) {
      const span = this.ctx.viewSpan?.();
      const x = this.ctx.rigX() + hs.x;
      if (!span || x < span[0] + 2 || x > span[1] - 2) this.ctx.lookAt?.(x);
    }
    if (this.lastEv) this._aim(this.lastEv);
    this.render();
    this.draw();
  }

  cancel() {
    this.held = null;
    this.spot = null;
    this.wireTarget = null;
    this.wireEnd = null;
    this.pointerId = null;
    this.tray.classList.remove("drop");
    this.render();
    this.draw();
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

  /** The placed piece under the pointer, or null. */
  pieceUnder(ev) {
    if (!this.active || !this.shown) return null;
    const p = this._rigPoint(ev);
    return p ? pieceAt(this.hello, this._sceneNow()?.pieces, p[0], p[1]) : null;
  }

  /** The piece whose wire plug is under the pointer, or null. */
  plugUnder(ev) {
    if (!this.active || !this.shown) return null;
    const p = this._rigPoint(ev);
    if (!p) return null;
    const span = this.ctx.viewSpan?.();
    const tol = span ? Math.max(0.3, 0.018 * (span[1] - span[0])) : 0.45;
    return plugAt(this.hello, this._sceneNow()?.pieces, this._mk(), p[0], p[1], tol);
  }

  _mk() {
    const mk = {};
    for (const [k, o] of Object.entries(this.scene?.own || {})) mk[k] = Number(o?.mk) || 0;
    return mk;
  }

  /** The piece that a held wire points at: {id, ok, cut}, or null. */
  _wireAim(ev) {
    const h = this.held;
    const pieces = this._sceneNow()?.pieces || [];
    const from = pieces.find((q) => q.id === h.wire);
    const p = this._rigPoint(ev);
    this.wireEnd = p;
    const t = p ? pieceAt(this.hello, pieces, p[0], p[1]) || plugAt(this.hello, pieces, this._mk(), p[0], p[1], 0.8) : null;
    if (!from || !t || t.id === from.id) return null;
    return { id: t.id, ok: wireOk(this.hello, from, t, this._mk()), cut: Array.isArray(from.to) && from.to.includes(t.id) };
  }

  /** The piece whose turn handle is under the pointer, or null. */
  handleUnder(ev) {
    if (!this.active || !this.shown) return null;
    const p = this._rigPoint(ev);
    if (!p) return null;
    const span = this.ctx.viewSpan?.();
    const tol = span ? Math.max(0.35, (0.022 * (span[1] - span[0])) / 1) : 0.5;
    let best = null;
    let bestD = tol;
    for (const q of this._sceneNow()?.pieces || []) {
      const h = turnHandle(this.hello, q);
      if (!h) continue;
      const d = Math.hypot(h[0] - p[0], h[1] - p[1]);
      if (d < bestD) {
        bestD = d;
        best = q;
      }
    }
    return best;
  }

  /** A press on the canvas. True when the machine takes it. */
  onDown(ev) {
    if (!this.active || !this.shown) return false;
    this.lastEv = ev;
    if (ev.button === 2) {
      if (this.held) {
        this.cancel();
        return true;
      }
      const t = this.pieceUnder(ev);
      if (t) {
        this.ctx.send({ cmd: "machine_take", id: t.id });
        this.ctx.sound?.("place");
        return true;
      }
      return false;
    }
    if (ev.button !== 0) return false;
    if (this.held && this.held.id == null && this.held.turn == null && this.held.wire == null) return false; // a click puts it down (clickPlace)
    let h = this.handleUnder(ev);
    let plug = this.plugUnder(ev);
    if (h && plug) {
      // Both near the pointer (a wide view): the nearer one wins
      const p = this._rigPoint(ev);
      const hp = turnHandle(this.hello, h);
      const wp = wirePoint(this.hello, plug, this._mk()[plug.key] || 0);
      if (Math.hypot(hp[0] - p[0], hp[1] - p[1]) < Math.hypot(wp[0] - p[0], wp[1] - p[1])) plug = null;
      else h = null;
    }
    if (plug) {
      // A wire from its plug: it follows the pointer until it is let go on a piece
      this.held = { wire: plug.id, key: plug.key };
      this.pointerId = ev.pointerId;
      this.wireTarget = this._wireAim(ev);
      this.render();
      this.draw();
      return true;
    }
    if (h) {
      this.held = { turn: h.id, key: h.key, a: clampTurn(this.hello, h.key, h.a), x0: h.x, h0: h.h, a0: h.a };
      this.pointerId = ev.pointerId;
      this.ctx.view.grabbed = h.id;
      this.render();
      this.draw();
      return true;
    }
    const t = this.pieceUnder(ev);
    if (!t) return false;
    const p = this._rigPoint(ev);
    this.held = { key: t.key, a: t.a, id: t.id, x0: t.x, h0: t.h, dx: p ? t.x - p[0] : 0, dy: p ? t.h - p[1] : 0 };
    this.pointerId = ev.pointerId;
    this._aim(ev);
    this.render();
    this.draw();
    return true;
  }

  /** A click with a piece from the tray: it goes down there. */
  clickPlace(ev) {
    if (!this.held || this.held.id != null || this.held.turn != null || this.held.wire != null) return false;
    this._aim(ev);
    // The first five: a click near the gold ghost puts the piece on it
    const hs = this._hintSpot();
    const onHint = Boolean(hs && hs.key === this.held.key && this.spot && Math.abs(this.spot.x - hs.x) < 4);
    if (onHint) this.spot = { x: hs.x, h: hs.h, ok: true };
    if (this.spot?.ok) {
      this.ctx.send({ cmd: "machine_place", key: this.held.key, x: this.spot.x, h: this.spot.h, a: this.held.a });
      this.ctx.sound?.("place");
      // The hinted piece is down: after a moment the view goes back to Boop for the launch
      if (hs && hs.key === this.held.key) setTimeout(() => this.ctx.home?.(), 700);
      // One more of the same kind stays in the hand while he has more (a row of pads is quick to lay)
      const left = (this.model().tiles.find((q) => q.key === this.held.key)?.left || 0) - 1;
      if (left <= 0) {
        this.held = null;
        this.spot = null;
      }
      this.render();
      this.draw();
    }
    return true;
  }

  onMove(ev) {
    this.lastEv = ev;
    if (!this.held) {
      const h = this.active && this.shown ? this.handleUnder(ev) || this.plugUnder(ev) || this.pieceUnder(ev) : null;
      const id = h ? h.id : -1;
      if (id !== this.hoverId) {
        this.hoverId = id;
        this.ctx.view.hover = id;
        this.draw();
      }
      return false;
    }
    if ((this.held.id != null || this.held.turn != null || this.held.wire != null) && ev.pointerId !== this.pointerId) return false;
    if (this.held.wire != null) {
      const t = this._wireAim(ev);
      const changed = JSON.stringify(t) !== JSON.stringify(this.wireTarget);
      this.wireTarget = t;
      if (changed) this.render();
      this.draw();
      return true;
    }
    this._aim(ev);
    this.tray.classList.toggle("drop", this.held.id != null && this._overTray(ev));
    this.draw();
    return this.held.id != null || this.held.turn != null;
  }

  onUp(ev) {
    if (!this.held || (this.held.id == null && this.held.turn == null && this.held.wire == null) || ev.pointerId !== this.pointerId) return false;
    const h = this.held;
    if (h.wire != null) {
      const t = this._wireAim(ev);
      if (t?.ok) {
        this.ctx.send({ cmd: "machine_link", id: h.wire, to: t.id });
        this.ctx.sound?.("place");
      }
      this.wireTarget = null;
      this.wireEnd = null;
    } else if (h.turn != null) {
      if (Math.abs(h.a - h.a0) > 0.2) {
        this.ctx.send({ cmd: "machine_move", id: h.turn, x: h.x0, h: h.h0, a: h.a });
        this.pending.set(h.turn, { x: h.x0, h: h.h0, a: h.a, t: performance.now() });
        this.ctx.sound?.("place");
      }
    } else if (this._overTray(ev)) {
      this.ctx.send({ cmd: "machine_take", id: h.id });
    } else if (this.spot?.ok && (Math.abs(this.spot.x - h.x0) > 1e-3 || Math.abs(this.spot.h - h.h0) > 1e-3)) {
      this.ctx.send({ cmd: "machine_move", id: h.id, x: this.spot.x, h: this.spot.h, a: h.a });
      const now = performance.now();
      // A platform takes the pieces on it along (the server moves them the same way)
      if (isDeck(this.hello, h.key)) {
        const deck = (this.scene?.pieces || []).find((q) => q.id === h.id);
        for (const q of deck ? ridersOf(this.hello, this.scene.pieces, deck) : []) {
          this.pending.set(q.id, { x: +(q.x + this.spot.x - h.x0).toFixed(2), h: +(q.h + this.spot.h - h.h0).toFixed(2), a: q.a, t: now });
        }
      }
      this.pending.set(h.id, { x: this.spot.x, h: this.spot.h, a: h.a, t: now });
      this.ctx.sound?.("place");
    }
    this.ctx.view.grabbed = -1;
    this.cancel();
    return true;
  }

  _aim(ev) {
    const p = this._rigPoint(ev);
    if (!p || !this.held) return;
    const h = this.held;
    if (h.turn != null) {
      const q = (this._sceneNow()?.pieces || []).find((r) => r.id === h.turn);
      if (!q) return;
      const cy = this.hello.pieces?.[q.key]?.where === "air" ? q.h : 0.3;
      const deg = (Math.atan2(p[1] - cy, p[0] - q.x) * 180) / Math.PI;
      h.a = Math.round(clampTurn(this.hello, q.key, deg));
      this.pending.set(h.turn, { x: q.x, h: q.h, a: h.a, t: performance.now() + 1e9 });
      return;
    }
    const x = p[0] + (h.dx || 0);
    const y = p[1] + (h.dy || 0);
    this.spot = spotFor(this.hello, this._sceneNow(h.id ?? -1), h.key, x, y, h.id ?? -1);
    if (h.id != null && this._overTray(ev)) this.spot = { ...this.spot, ok: false, tray: true };
  }

  /** Each frame: a held piece near the page's edge scrolls the view along the track. */
  update(dt) {
    this.ctx.view.span = this.ctx.viewSpan?.() || null;
    if (!this.held || this.held.turn != null || !this.lastEv || !this.active) return;
    const c = this.ctx.canvas;
    const r = c?.getBoundingClientRect?.();
    if (!r || this._overTray(this.lastEv)) return;
    const x = this.lastEv.clientX - r.left;
    let dir = 0;
    if (x < EDGE_PX) dir = -1 + x / EDGE_PX;
    else if (x > r.width - EDGE_PX) dir = (x - (r.width - EDGE_PX)) / EDGE_PX;
    if (!dir) return;
    this.ctx.pan?.(-dir * EDGE_SPEED * r.width * dt);
    this._aim(this.lastEv);
    this.draw();
  }

  draw() {
    const v = this.ctx.view;
    const rx = this.ctx.rigX();
    const ry = this.ctx.rigY();
    const s = this._sceneNow();
    const mk = {};
    for (const [k, o] of Object.entries(s?.own || {})) mk[k] = Number(o?.mk) || 0;
    v.showArrows = this.active && this.shown;
    // The wires, and a wire in the hand (contraption-1)
    const hw = this.held?.wire != null && this.wireEnd ? { from: this.held.wire, end: this.wireEnd, target: this.wireTarget } : null;
    v.setWires(s ? wiresOf(this.hello, s.pieces, mk) : [], hw);
    const hidden = this.held?.id != null ? this.held.id : -1;
    v.setPieces(s ? s.pieces : [], mk, rx, ry, hidden);
    v.setSpent(this.phase === "room" ? [] : s?.spent || []);
    v.setTrace(s?.trace || null, s?.trace ? s.trace.sig === s.sig : false);
    const h = this.held;
    const hs = this.active && this.shown ? this._hintSpot() : null;
    v.setHint(hs);
    if (h && h.turn == null && this.spot && this.active) {
      v.setGhost({ key: h.key, x: this.spot.x, h: this.spot.h, a: h.a, mk: mk[h.key] || 0, ok: this.spot.ok });
    } else v.setGhost(null);
  }

  cursor(ev) {
    if (this.held?.wire != null) return this.wireTarget ? (this.wireTarget.ok ? "copy" : "not-allowed") : "grabbing";
    if (this.held) return this.held.turn != null || this.held.id != null ? "grabbing" : this.spot?.ok === false ? "not-allowed" : "copy";
    const hu = this.handleUnder(ev);
    const pu = this.plugUnder(ev);
    if (hu && pu) {
      const p = this._rigPoint(ev);
      const hp = turnHandle(this.hello, hu);
      const wp = wirePoint(this.hello, pu, this._mk()[pu.key] || 0);
      return Math.hypot(hp[0] - p[0], hp[1] - p[1]) < Math.hypot(wp[0] - p[0], wp[1] - p[1]) ? "alias" : "crosshair";
    }
    if (hu) return "alias";
    if (pu) return "crosshair";
    return this.pieceUnder(ev) ? "grab" : "";
  }

  /** For the checks and the pictures (no control beyond what a player can do). */
  state() {
    return {
      shown: !this.tray.hidden,
      guide: this.guide ? JSON.parse(JSON.stringify(this.guide)) : null,
      hint: this._hintSpot(),
      held: this.held ? { ...this.held } : null,
      spot: this.spot ? { ...this.spot } : null,
      scene: this.scene ? JSON.parse(JSON.stringify(this.scene)) : null,
      tray: this.model(),
      view: this.ctx.view.stats(),
    };
  }
}

export { turnOf };
