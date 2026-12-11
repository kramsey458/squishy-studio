/**
 * Picks on his track on the page (server/track_picks.py, SCENE.range.tpicks).
 *
 * Gold flags stand along Your Track. A flight past a flag for the first time, or one launch that
 * smashes enough, gives a pick: three powers. The powers stay on Boop for all later launches. A
 * power can pair with another power or with a piece of his machine (the card says which piece).
 *
 * Here: his powers in the top bar (a click switches one off or on), the next flag, the pick panel
 * at the side, the gold flags in 3D, and the pictures and body marks of the track's own powers. All
 * text is in the top band or in the panel: nothing over Boop.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { addArt, powerArt } from "./range_run.js";
import { addLooks } from "./run_marks.js";

const TP_CSS = `
.tp-bar{display:flex;align-items:center;gap:8px;pointer-events:auto;color:var(--rg-chalk);font:600 13px var(--rg-font)}
.tp-bar[hidden]{display:none}
.tp-pows{display:flex;gap:3px;align-items:center;flex-wrap:nowrap;max-width:24vw}
.tp-pows.many{gap:0}
.tp-pows.many .tp-chip{margin-left:-15px;box-shadow:-2px 0 0 var(--rg-ink)}
.tp-pows.many .tp-chip:first-child{margin-left:0}
.tp-pows .tp-chip:hover{position:relative;z-index:2}
.tp-pows.many .tp-pp{margin-left:4px}
.tp-chip{all:unset;cursor:pointer;flex:none;width:26px;height:28px;border-radius:7px;background:var(--rg-ink2);display:grid;place-items:center}
.tp-chip svg{width:24px;height:26px}
.tp-chip.off{opacity:0.3;filter:grayscale(1)}
.tp-chip:hover,.tp-chip:focus-visible{box-shadow:0 0 0 2px var(--rg-gold)}
.tp-next{display:flex;align-items:center;gap:5px;white-space:nowrap}
.tp-next svg{width:14px;height:18px}
.tp-pp{flex:none;font:800 11px var(--rg-font);color:var(--rg-ink);background:var(--rg-gold);border-radius:999px;padding:2px 8px;white-space:nowrap}
.rr-card .tp-piece{font:700 12px var(--rg-font);color:var(--rg-dim);border-radius:8px;padding:2px 7px;border:1.5px dashed #cdbfa6;margin-top:2px}
.rr-card .tp-piece.has{background:var(--rg-gold);color:var(--rg-ink);border:1.5px solid var(--rg-gold);font-weight:800}
.rr-card .tp-mach{font:800 11px var(--rg-font);color:#2f7fd6}
.tp-foot{margin:10px 0 0;color:var(--rg-dim);font:600 12px var(--rg-font)}
`;

const FLAG_SVG = `<svg viewBox="0 0 14 18" aria-hidden="true"><path d="M2 1 L2 17" stroke="#f6b93b" stroke-width="2" stroke-linecap="round"/><path d="M3 2 L13 5 L3 8 Z" fill="#f6b93b"/></svg>`;
const TAG_WORD = { break: "Break", reach: "Reach", far: "Far", tough: "Tough" };

function el(doc, tag, cls, text) {
  const e = doc.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

/** A distance mark in words ("130 m", "2.5 km"). */
export function markText(m) {
  const v = Number(m) || 0;
  return v >= 1000 ? `${+(v / 1000).toFixed(1)} km` : `${Math.round(v)} m`;
}

// The pictures of the track's own powers (client/src/range_run.js powerArt)
addArt({
  rush: ({ boop, ground, motion }) => ground + `<g transform="translate(6 0)">${boop()}</g>` + motion(30, 62) + motion(24, 80) +
    `<path d="M80 74 l6 -8 l4 6 l6 -10" fill="none" stroke="#c2583e" stroke-width="3" stroke-linecap="round"/>` +
    `<rect x="78" y="80" width="14" height="10" fill="#bfe6ff" stroke="#2b211c" stroke-width="2"/><path d="M82 82 l6 6" stroke="#2b211c" stroke-width="1.5"/>`,
  echo: ({ boop, ground }) => ground + `<g opacity="0.3" transform="translate(-22 -10)">${boop()}</g>` + boop() +
    `<path d="M30 102 l40 0" stroke="#f47a1c" stroke-width="5" stroke-linecap="round"/>` +
    `<path d="M74 40 q10 -10 0 -20 M82 46 q16 -16 0 -32" fill="none" stroke="#f6b93b" stroke-width="3" stroke-linecap="round"/>`,
  bolt: ({ boop, ground }) => ground + boop() +
    `<path d="M70 4 L58 30 L68 30 L58 56 L84 22 L72 22 L80 4 Z" fill="#ffd25e" stroke="#2b211c" stroke-width="2.5" stroke-linejoin="round"/>` +
    `<rect x="8" y="88" width="22" height="16" rx="3" fill="#f47a1c" stroke="#2b211c" stroke-width="2.5"/>`,
  pinball: ({ boop, ground }) => ground + boop() +
    `<circle cx="18" cy="30" r="9" fill="#c9d2da" stroke="#2b211c" stroke-width="2.5"/><circle cx="15" cy="27" r="2.5" fill="#fff"/>` +
    `<path d="M26 36 L40 52 M70 20 L86 40 M88 48 L76 70" stroke="#f47a1c" stroke-width="3" stroke-dasharray="4 4" stroke-linecap="round"/>` +
    `<circle cx="86" cy="40" r="5" fill="#e2433a" stroke="#2b211c" stroke-width="2"/>`,
  target: ({ boop, ground }) => ground + `<g transform="translate(-14 0)">${boop()}</g>` +
    `<circle cx="80" cy="76" r="15" fill="#fff" stroke="#2b211c" stroke-width="2.5"/><circle cx="80" cy="76" r="9" fill="#e2433a"/><circle cx="80" cy="76" r="3.5" fill="#fff"/>` +
    `<path d="M50 52 Q64 44 70 62" fill="none" stroke="#a89a85" stroke-width="2.5" stroke-dasharray="4 4"/>`,
  boom: ({ boop, ground, arrow }) => ground + `<g transform="translate(14 -22) scale(0.8)">${boop()}</g>` +
    `<rect x="12" y="78" width="22" height="28" rx="4" fill="#d8243a" stroke="#2b211c" stroke-width="2.5"/>` +
    `<path d="M10 72 l6 -10 l4 8 l8 -12 l2 12 l8 -6" fill="none" stroke="#f6b93b" stroke-width="3" stroke-linejoin="round"/>` + arrow(70, 100, -30, "#3f9d62"),
  quake: ({ boop, ground }) => ground + `<g transform="translate(0 -6)">${boop()}</g>` +
    `<path d="M20 106 l8 -6 l6 6 l8 -8 l8 8 l8 -6 l8 6 l8 -7 l6 7" fill="none" stroke="#7d5230" stroke-width="3" stroke-linejoin="round"/>` +
    `<rect x="78" y="88" width="10" height="10" fill="#c2583e" stroke="#2b211c" stroke-width="2" transform="rotate(20 83 93)"/>` +
    `<rect x="12" y="86" width="9" height="9" fill="#c2583e" stroke="#2b211c" stroke-width="2" transform="rotate(-15 16 90)"/>`,
  bomb: ({ boop, ground }) => ground + `<g transform="translate(0 6)">${boop()}</g>` +
    `<circle cx="50" cy="14" r="11" fill="#2f3438" stroke="#2b211c" stroke-width="2"/><path d="M56 6 q6 -6 12 -2" fill="none" stroke="#a8743f" stroke-width="2.5"/>` +
    `<path d="M70 -2 l3 5 l5 -1 l-3 5 l4 4 l-6 0" fill="#f47a1c"/>`,
});

// The body marks of the track's own powers (client/src/run_marks.js)
addLooks(({ THREE: T, std, shiny, sph, cyl, cone }) => ({
  rush: {
    at: ["head", 0.35, -0.9, 0],
    build() {
      const g = new T.Group();
      const m = std(0xc2583e, { roughness: 0.4 });
      for (let i = 0; i < 3; i++) {
        const s = new T.Mesh(new T.BoxGeometry(0.9 - i * 0.18, 0.09, 0.09), m);
        s.position.set(-0.4 - i * 0.1, 0.25 - i * 0.25, 0);
        g.add(s);
      }
      return g;
    },
    sway: 0.4,
  },
  echo: {
    size: 1.4,
    at: ["torso", 0, 0, 0],
    build() {
      const g = new T.Group();
      for (let i = 0; i < 2; i++) {
        const t = new T.Mesh(new T.TorusGeometry(0.95 + i * 0.35, 0.05, 6, 28), new T.MeshBasicMaterial({ color: 0xf6b93b, transparent: true, opacity: 0.7 - i * 0.3 }));
        t.rotation.x = Math.PI / 2;
        g.add(t);
      }
      return g;
    },
    flicker: 1,
  },
  bolt: {
    at: ["torso", 0.1, 0, 0.75],
    build() {
      const g = new T.Group();
      const m = std(0xffd25e, { roughness: 0.3, emissive: 0x6b4a00 });
      const a = new T.Mesh(new T.BoxGeometry(0.22, 0.6, 0.1), m);
      a.position.set(0.06, 0.25, 0);
      a.rotation.z = -0.4;
      const b = new T.Mesh(new T.BoxGeometry(0.22, 0.6, 0.1), m);
      b.position.set(-0.06, -0.25, 0);
      b.rotation.z = -0.4;
      g.add(a, b);
      return g;
    },
  },
  pinball: {
    at: ["head", 0, 0, 0],
    build() {
      const g = new T.Group();
      const b = sph(0.32, shiny(0xc9d2da), 16, 12);
      g.add(b);
      g.userData.orbit = b;
      return g;
    },
    spin: 3.2,
  },
  target: {
    at: ["torso", 0, 0, 0.8],
    build() {
      const g = new T.Group();
      const cols = [0xffffff, 0xe2433a, 0xffffff];
      [0.5, 0.33, 0.14].forEach((r, i) => {
        const d = cyl(r, r, 0.04 + i * 0.01, std(cols[i], { roughness: 0.5 }), 20);
        d.rotation.x = Math.PI / 2;
        d.position.z = i * 0.012;
        g.add(d);
      });
      return g;
    },
  },
  boom: {
    at: ["torso", 0.1, -0.95, -0.2],
    build() {
      const g = new T.Group();
      const b = cyl(0.32, 0.32, 0.8, std(0xd8243a, { roughness: 0.4 }), 14);
      g.add(b);
      for (const y of [-0.28, 0.28]) {
        const r = new T.Mesh(new T.TorusGeometry(0.33, 0.04, 6, 16), shiny(0x5f6b7a));
        r.rotation.x = Math.PI / 2;
        r.position.y = y;
        g.add(r);
      }
      return g;
    },
  },
  quake: {
    at: ["pelvis", -1.9, 0, 0],
    build() {
      const g = new T.Group();
      const m = std(0x7d5230, { roughness: 0.9 });
      for (let i = 0; i < 5; i++) {
        const r = new T.Mesh(new T.DodecahedronGeometry(0.16 + 0.05 * (i % 2)), m);
        const a = (i / 5) * Math.PI * 2;
        r.position.set(Math.cos(a) * 0.8, 0, Math.sin(a) * 0.5);
        g.add(r);
      }
      return g;
    },
  },
  bomb: {
    size: 1.4,
    at: ["head", 1.05, 0.3, 0],
    build() {
      const g = new T.Group();
      const b = sph(0.42, std(0x2f3438, { roughness: 0.3, metalness: 0.3 }), 16, 12);
      b.position.y = 0.4;
      g.add(b);
      const f = cyl(0.04, 0.04, 0.35, std(0xa8743f));
      f.position.set(0.12, 0.92, 0);
      f.rotation.z = -0.4;
      g.add(f);
      const spark = cone(0.09, 0.2, new T.MeshBasicMaterial({ color: 0xf47a1c }));
      spark.position.set(0.22, 1.12, 0);
      g.add(spark);
      return g;
    },
    flicker: 1,
  },
}));

/**
 * The picks of his track. ``send(cmd)``: a command to the server. ``preview(look)``: the look that
 * the player points at ("" for none). Returns {bar, update, keydown, blocksCard, looks, panelOpen, state}.
 */
export function createTrackPicks(doc, { send, preview }) {
  const style = el(doc, "style");
  style.textContent = TP_CSS;
  doc.head.appendChild(style);

  const bar = el(doc, "div", "tp-bar");
  bar.id = "range-tp-bar";
  bar.hidden = true;
  const next = el(doc, "span", "tp-next");
  const pows = el(doc, "div", "tp-pows");
  bar.append(next, pows);

  const panel = el(doc, "div", "rr-panel");
  panel.id = "range-tp-pick";
  panel.hidden = true;
  doc.body.append(panel);

  let tp = { owned: [], pending: 0, offer: [] };
  let ctx = { on: false, track: false, phase: "off", top: 80 };
  let pickKey = "";
  let barKey = "";

  function pick(i) {
    const p = (tp.offer || [])[i];
    if (!p) return;
    preview("");
    panel.hidden = true;
    pickKey = "";
    send({ cmd: "range_run", op: "tpick", id: p.id });
  }

  function renderPick() {
    const simple = Boolean(ctx.simple); // the first five: a picture, a name and a few words, no tags
    const key = JSON.stringify([tp.pending, (tp.offer || []).map((p) => p.id), tp.why?.mark, simple]);
    if (key === pickKey) return;
    pickKey = key;
    panel.textContent = "";
    panel.append(el(doc, "h2", "", (tp.owned || []).length ? "New power! Pick one" : "Your first power! Pick one"));
    const why = tp.why?.text ? `${tp.why.text}. ` : "";
    panel.append(el(doc, "p", "rr-sub", simple ? `${why}It stays on Boop.` : `${why}It stays on Boop for every launch, and the powers stack.`));
    const cards = el(doc, "div", "rr-cards");
    (tp.offer || []).forEach((p, i) => {
      const c = el(doc, "button", "rr-card");
      c.type = "button";
      c.id = `btn-tp-pick-${i + 1}`;
      c.innerHTML = powerArt(p.look);
      c.append(el(doc, "kbd", "", String(i + 1)), el(doc, "div", "rr-name", p.name), el(doc, "div", "rr-words", p.words));
      c.addEventListener("click", () => pick(i));
      c.addEventListener("pointerenter", () => preview(p.look));
      c.addEventListener("pointerleave", () => preview(""));
      c.addEventListener("focus", () => preview(p.look));
      cards.append(c);
      if (simple) return;
      const tags = el(doc, "div", "rr-tags");
      for (const t of p.tags || []) {
        const bad = t.startsWith("-");
        const w = TAG_WORD[bad ? t.slice(1) : t];
        if (w) tags.append(el(doc, "span", `rr-tag${bad ? " bad" : ""}`, `${bad ? "−" : "+"} ${w}`));
      }
      c.append(tags);
      if (p.track) c.append(el(doc, "div", "tp-mach", "Acts on your machine"));
      for (const name of p.pairs || []) c.append(el(doc, "div", "rr-pair", `Pair: ${name}`));
      // A pair with a piece of his machine: gold when the piece is on his track, else the piece to try
      const pieces = [...(p.pieces || [])].sort((a, b) => Number(b.has) - Number(a.has)).slice(0, 2);
      for (const pp of pieces) {
        // "a Spring", but "Balloons" and "Rollers" (a plural name has no "a"; "Press" is one)
        const many = /[^s]s$/.test(String(pp.piece_name || ""));
        const t = el(doc, "div", `tp-piece${pp.has ? " has" : ""}`, pp.has ? `${pp.name} with your ${pp.piece_name}` : `Try it with ${many ? "" : "a "}${pp.piece_name}`);
        t.title = pp.words;
        c.append(t);
      }
    });
    panel.append(cards);
    const more = Math.max(0, (Number(tp.pending) || 0) - 1);
    const foot = more > 0 ? `${more} more ${more === 1 ? "pick waits" : "picks wait"}. ` : "";
    if (!simple) panel.append(el(doc, "p", "tp-foot", `${foot}Click a power in the top bar to switch it off or on.`));
    else if (foot) panel.append(el(doc, "p", "tp-foot", foot.trim()));
  }

  function renderBar() {
    const key = JSON.stringify([tp.owned, tp.next, tp.smash_next, tp.combos, tp.piece_pairs, ctx.noSmash]);
    if (key === barKey) return;
    barKey = key;
    next.textContent = "";
    next.innerHTML = FLAG_SVG;
    const parts = [];
    const short = (tp.owned || []).length > 7; // a full bar: the short words (the title keeps the long ones)
    if (tp.next != null) parts.push(short ? `Next power ${markText(tp.next)}` : `New power at ${markText(tp.next)}`);
    if (tp.smash_next != null && !short && !ctx.noSmash) parts.push(`or smash $${Math.round(tp.smash_next)}`);
    next.append(parts.join(" "));
    next.title = "Fly past the next gold flag, or smash this much in one launch, for a new power";
    pows.textContent = "";
    for (const p of tp.owned || []) {
      const c = el(doc, "button", `tp-chip${p.on ? "" : " off"}`);
      c.type = "button";
      c.title = `${p.name}: ${p.words}. Click to switch ${p.on ? "off" : "on"}.`;
      c.innerHTML = powerArt(p.look);
      c.addEventListener("click", () => send({ cmd: "range_run", op: "ttoggle", id: p.id }));
      pows.append(c);
    }
    // Many powers: the chips overlap like a hand of cards (the pointer lifts one)
    const many = (tp.owned || []).length > 7;
    pows.classList.toggle("many", many);
    // The pairs that act now: one or two names, then a count (its title names them all)
    const pairs = [...(tp.combos || []), ...(tp.piece_pairs || [])];
    const named = many ? 1 : 2;
    for (const cb of pairs.slice(0, named)) {
      const c = el(doc, "span", "tp-pp", cb.name);
      c.title = cb.words;
      pows.append(c);
    }
    if (pairs.length > named) {
      const c = el(doc, "span", "tp-pp", `+${pairs.length - named}`);
      c.title = pairs.slice(named).map((x) => `${x.name}: ${x.words}`).join("\n");
      pows.append(c);
    }
  }

  /** Each scene: ``t`` SCENE.range.tpicks; ``c`` {on, track (Your Track, no run), phase, top}. */
  function update(t, c) {
    tp = t && typeof t === "object" ? t : { owned: [], pending: 0, offer: [] };
    ctx = { ...ctx, ...c };
    const show = ctx.on && ctx.track;
    bar.hidden = !show || ctx.noBar || (ctx.phase === "flight" && !(tp.owned || []).length);
    if (!bar.hidden) renderBar();
    panel.style.top = `${Math.round(ctx.top + 12)}px`;
    // (``hold``: the first five keeps the pick for after his first piece has thrown him)
    const showPick = show && !ctx.hold && ctx.phase !== "flight" && (Number(tp.pending) || 0) > 0 && (tp.offer || []).length > 0;
    panel.hidden = !showPick;
    if (showPick) renderPick();
    else pickKey = "";
  }

  function keydown(ev) {
    if (panel.hidden) return false;
    const code = ev.code;
    if (code === "KeyV" || code === "Tab") return false; // the replay and the overview still work
    const i = { Digit1: 0, Digit2: 1, Digit3: 2, Numpad1: 0, Numpad2: 1, Numpad3: 2 }[code];
    if (i != null && !ev.ctrlKey && !ev.metaKey && !ev.altKey && !ev.repeat) pick(i);
    ev.preventDefault();
    ev.stopPropagation();
    return true;
  }

  return {
    bar,
    update,
    keydown,
    /** The pick shows in the card's place. */
    blocksCard: () => !panel.hidden,
    /** The looks of his powers that are on (the marks on his body), on his track only. */
    looks: () => (ctx.on && ctx.track ? (tp.owned || []).filter((p) => p.on).map((p) => p.look) : []),
    panelOpen: () => !panel.hidden,
    state: () => tp,
  };
}

/**
 * The gold flags along his track in 3D: a pole with a pennant at each mark. The next flag is bright
 * and its pennant waves; a passed flag is pale. They stand behind the track's line. No text.
 */
export class TrackFlags {
  constructor(parent) {
    this.root = new THREE.Group();
    this.root.name = "track-flags";
    parent.add(this.root);
    this.flags = [];
    this._t = 0;
    const poleGeo = new THREE.CylinderGeometry(0.05, 0.05, 3.2, 8);
    poleGeo.translate(0, 1.6, 0);
    const pen = new THREE.BufferGeometry();
    pen.setAttribute("position", new THREE.Float32BufferAttribute([0, 0, 0, 1.3, -0.4, 0, 0, -0.8, 0], 3));
    pen.computeVertexNormals();
    this._geo = { pole: poleGeo, pen, knob: new THREE.SphereGeometry(0.11, 10, 8) };
    this._mat = {
      gold: new THREE.MeshStandardMaterial({ color: 0xf6b93b, roughness: 0.35, metalness: 0.4, emissive: 0x4a3000, side: THREE.DoubleSide }),
      next: new THREE.MeshStandardMaterial({ color: 0xffc94d, roughness: 0.3, metalness: 0.3, emissive: 0x8a5a00, side: THREE.DoubleSide }),
      done: new THREE.MeshStandardMaterial({ color: 0xcfc6b4, roughness: 0.7, side: THREE.DoubleSide }),
      pole: new THREE.MeshStandardMaterial({ color: 0x5f6b7a, roughness: 0.5, metalness: 0.5 }),
    };
    // The puffs of the track's powers in a flight (Kaboom, Echo, Quake): a ring that grows and fades
    this._puffGeo = new THREE.RingGeometry(0.75, 1.0, 40);
    this._puffs = [];
    this._seen = new Set();
  }

  /** SCENE.range.tpfx: [[kind, x, y], ...] of this flight (true places: the page's world). */
  puffs(list) {
    const col = { kaboom: 0xf47a1c, echo: 0xf6b93b, quake: 0x8a5a2b };
    const now = new Set();
    for (const e of Array.isArray(list) ? list : []) {
      const key = e.join(":");
      now.add(key);
      if (this._seen.has(key)) continue;
      const m = new THREE.Mesh(this._puffGeo, new THREE.MeshBasicMaterial({ color: col[e[0]] || 0xffffff, transparent: true, opacity: 0.85, side: THREE.DoubleSide, depthWrite: false }));
      m.position.set(Number(e[1]) || 0, Number(e[2]) || 0, 0.6);
      m.userData.age = 0;
      m.userData.big = e[0] === "kaboom" ? 4.5 : e[0] === "quake" ? 3.5 : 2.2;
      this.root.add(m);
      this._puffs.push(m);
    }
    this._seen = now;
  }

  _flag() {
    const g = new THREE.Group();
    const pole = new THREE.Mesh(this._geo.pole, this._mat.pole);
    const pen = new THREE.Mesh(this._geo.pen, this._mat.gold);
    pen.position.set(0.04, 3.15, 0);
    const knob = new THREE.Mesh(this._geo.knob, this._mat.gold);
    knob.position.y = 3.25;
    g.add(pole, pen, knob);
    g.userData = { pen, knob };
    this.root.add(g);
    return g;
  }

  /** Each frame. ``mv``: the machine view (its rigX, rigY, span); ``tp``: SCENE.range.tpicks. */
  update(dt, mv, tp, on) {
    this._t += dt;
    for (let i = this._puffs.length - 1; i >= 0; i--) {
      const m = this._puffs[i];
      m.userData.age += dt;
      const a = m.userData.age / 0.7;
      if (a >= 1) {
        this.root.remove(m);
        m.material.dispose();
        this._puffs.splice(i, 1);
        continue;
      }
      m.scale.setScalar(0.4 + a * m.userData.big);
      m.material.opacity = 0.85 * (1 - a);
    }
    const marks = on && tp && Array.isArray(tp.marks) ? tp.marks : [];
    this.root.visible = on;
    if (!marks.length) return;
    while (this.flags.length < marks.length) this.flags.push(this._flag());
    const passed = Number(tp.passed) || 0;
    const span = mv.span;
    const w = span ? Math.max(1, span[1] - span[0]) : 60;
    const k = Math.max(1, w / 55); // a far view: larger flags, so they still read
    for (let i = 0; i < this.flags.length; i++) {
      const f = this.flags[i];
      if (i >= marks.length) {
        f.visible = false;
        continue;
      }
      const x = mv.rigX + Number(marks[i]);
      f.visible = !span || (x > span[0] - w && x < span[1] + w);
      if (!f.visible) continue;
      const top = Array.isArray(tp.mark_h) ? Number(tp.mark_h[i]) || 0 : 0; // on a house or a heap: on its top
      f.position.set(x, mv.rigY + top, -1.3);
      const isNext = i === passed;
      const mat = i < passed ? this._mat.done : isNext ? this._mat.next : this._mat.gold;
      f.userData.pen.material = mat;
      f.userData.knob.material = mat;
      f.userData.pen.rotation.y = isNext ? Math.sin(this._t * 2.6) * 0.35 : 0;
      f.scale.setScalar(k * (isNext ? 1.25 : i < passed ? 0.8 : 1));
    }
  }
}
