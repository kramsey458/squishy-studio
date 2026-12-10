/**
 * Runs with picks on the page (server/range_run.py, server/range_powers.py, SCENE.range.runmode).
 *
 * A run is a chain of six short challenges. He has three tries at each. A clear gives a pick: three
 * powers, each a picture of what it does to Boop, a name and a few words. The powers stack. Three
 * misses end the run. The run pays by how far he got, and good runs add powers to the pool.
 *
 * Here: the Run button in the top bar, the run's row in the top bar (the chain, the tries, the
 * powers), the start panel, the pick panel and the end panel. All text is in the top band or in a
 * panel at the side: nothing over Boop. ``powerArt`` draws a power's picture (an SVG string).
 */

export const RUN_CSS = `
.rr-btn.rg-btn{font-weight:800}
.rr-btn.rr-new{box-shadow:0 0 0 2px var(--rg-gold),0 0 14px rgba(246,185,59,0.55)}
.rr-bar{display:flex;align-items:center;gap:10px;pointer-events:auto;color:var(--rg-chalk);font:600 13px var(--rg-font)}
.rr-bar[hidden]{display:none}
.rr-chain{display:flex;gap:4px;align-items:center}
.rr-dot{width:10px;height:10px;border-radius:50%;border:2px solid var(--rg-ink3);background:transparent;box-sizing:border-box}
.rr-dot.t3,.rr-dot.t4{width:13px;height:13px}
.rr-dot.done{background:var(--rg-gold);border-color:var(--rg-gold)}
.rr-dot.now{border-color:var(--rg-chalk);background:rgba(255,244,220,0.25)}
.rr-dot.far{border-radius:3px}
.rr-tries{display:flex;gap:3px;align-items:center}
.rr-try{width:9px;height:9px;border-radius:50%;background:var(--rg-hurt)}
.rr-try.used{background:transparent;border:2px solid var(--rg-ink3);box-sizing:border-box}
.rr-pows{display:flex;gap:2px;align-items:center}
.rr-chip{width:26px;height:28px;border-radius:7px;background:var(--rg-ink2);display:grid;place-items:center}
.rr-chip svg{width:24px;height:26px}
.rr-combo{font:800 11px var(--rg-font);color:var(--rg-ink);background:var(--rg-gold);border-radius:999px;padding:2px 8px;white-space:nowrap}
.rr-panel{position:fixed;z-index:40;right:16px;width:min(600px,calc(100vw - 32px));background:var(--rg-paper);color:var(--rg-ink);
  border-radius:16px;box-shadow:var(--rg-shadow);font:500 14px var(--rg-font);padding:16px 18px 14px;box-sizing:border-box;pointer-events:auto}
.rr-panel[hidden]{display:none}
.rr-panel h2{margin:0 0 2px;font:800 22px var(--rg-font)}
.rr-panel .rr-sub{color:var(--rg-dim);margin:0 0 12px;font-weight:600}
.rr-panel .rr-lines{margin:0 0 12px;padding:0;list-style:none;display:grid;gap:6px}
.rr-panel .rr-lines li{display:flex;gap:8px;align-items:center}
.rr-panel .rr-lines li b{min-width:22px;height:22px;border-radius:50%;background:var(--rg-ink);color:var(--rg-chalk);display:grid;place-items:center;font-size:12px}
.rr-cards{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.rr-card{all:unset;box-sizing:border-box;cursor:pointer;background:#fff;border-radius:12px;padding:8px 8px 10px;display:flex;flex-direction:column;align-items:center;
  gap:4px;box-shadow:0 0 0 2px var(--rg-paper3);text-align:center;position:relative}
.rr-card:hover,.rr-card:focus-visible{box-shadow:0 0 0 3px var(--rg-gold);transform:translateY(-2px)}
.rr-card svg{width:120px;height:120px}
.rr-card .rr-name{font:800 16px var(--rg-font)}
.rr-card .rr-words{font:600 13px var(--rg-font);color:var(--rg-dim);min-height:2.4em}
.rr-card kbd,.rr-panel kbd{font:800 11px var(--rg-font);background:var(--rg-ink);color:var(--rg-chalk);border-radius:5px;padding:1px 6px}
.rr-card > kbd{position:absolute;top:8px;left:8px}
.rr-tags{display:flex;gap:4px;flex-wrap:wrap;justify-content:center}
.rr-tag{font:800 11px var(--rg-font);border-radius:999px;padding:1px 7px;background:#dcefe2;color:var(--rg-go2)}
.rr-tag.bad{background:#f7ddd5;color:var(--rg-hurt)}
.rr-pair{font:800 12px var(--rg-font);background:var(--rg-gold);color:var(--rg-ink);border-radius:8px;padding:2px 8px;margin-top:2px}
.rr-actions{display:flex;gap:8px;justify-content:flex-end;margin-top:14px}
.rr-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:6px 0}
.rr-row .rr-chip{background:var(--rg-paper2);width:46px;height:50px}
.rr-row .rr-chip svg{width:44px;height:48px}
.rr-big{font:800 26px var(--rg-font)}
.rr-pay{font:800 20px var(--rg-font);color:var(--rg-gold2)}
.rr-stats{display:flex;gap:16px;color:var(--rg-dim);font-weight:700;margin:4px 0 0}
`;

// Boop's picture: a coral body, an ink line (the Range's colours, range_look/ui_css.js)
const SKIN = "#ff8a66";
const INK = "#2b211c";
const LINE = `stroke="${INK}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"`;

/** Boop in the picture (viewBox 0 0 100 110). ``o``: {sx, sy, skin, arms, legs, head, ball}. */
function boop(o = {}) {
  const skin = o.skin || SKIN;
  const sx = o.sx || 1;
  const sy = o.sy || 1;
  const hr = 17 * (o.head || 1);
  const t = `translate(50 104) scale(${sx} ${sy}) translate(-50 -104)`;
  if (o.ball) {
    return `<g transform="${t}"><circle cx="50" cy="72" r="26" fill="${skin}" ${LINE}/>` +
      `<circle cx="43" cy="66" r="2.6" fill="${INK}"/><circle cx="56" cy="66" r="2.6" fill="${INK}"/>` +
      `<path d="M33 84 Q50 96 67 84" fill="none" ${LINE}/></g>`;
  }
  const al = o.arms || 1;
  const ll = o.legs || 1;
  const arm = (x0, dir) => `<path d="M${x0} 64 L${x0 + dir * 14 * al} ${64 + 13 * al}" fill="none" stroke="${INK}" stroke-width="10" stroke-linecap="round"/>` +
    `<path d="M${x0} 64 L${x0 + dir * 14 * al} ${64 + 13 * al}" fill="none" stroke="${skin}" stroke-width="5" stroke-linecap="round"/>`;
  const leg = (x0, dir) => `<path d="M${x0} 86 L${x0 + dir * 3} ${86 + 15 * ll}" fill="none" stroke="${INK}" stroke-width="11" stroke-linecap="round"/>` +
    `<path d="M${x0} 86 L${x0 + dir * 3} ${86 + 15 * ll}" fill="none" stroke="${skin}" stroke-width="6" stroke-linecap="round"/>`;
  const legY = 86 + 15 * ll;
  const lift = 104 - (legY + 4); // long legs: the feet still stand on the line
  return `<g transform="${t}"><g transform="translate(0 ${Math.min(0, lift)})">` +
    arm(38, -1) + arm(62, 1) + leg(44, -1) + leg(56, 1) +
    `<ellipse cx="50" cy="72" rx="16" ry="17" fill="${skin}" ${LINE}/>` +
    `<circle cx="50" cy="${55 - hr}" r="${hr}" fill="${skin}" ${LINE}/>` +
    `<circle cx="44" cy="${53 - hr}" r="2.4" fill="${INK}"/><circle cx="56" cy="${53 - hr}" r="2.4" fill="${INK}"/>` +
    `<path d="M45 ${60 - hr} Q50 ${64 - hr} 55 ${60 - hr}" fill="none" stroke="${INK}" stroke-width="2.4" stroke-linecap="round"/>` +
    `</g></g>`;
}

const arrow = (x, y, dy, col = INK) =>
  `<path d="M${x} ${y} L${x} ${y + dy}" stroke="${col}" stroke-width="3" stroke-linecap="round"/>` +
  `<path d="M${x - 5} ${y + dy - Math.sign(dy) * 5} L${x} ${y + dy} L${x + 5} ${y + dy - Math.sign(dy) * 5}" fill="none" stroke="${col}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>`;
const ground = `<path d="M6 106 L94 106" stroke="#cbb994" stroke-width="3" stroke-linecap="round"/>`;
const motion = (x, y) => `<path d="M${x} ${y} l-12 0 M${x} ${y + 8} l-18 0 M${x} ${y + 16} l-10 0" stroke="#a89a85" stroke-width="2.5" stroke-linecap="round"/>`;

// Each look: the picture of what the power does (Boop, his mark, and one sign of the effect)
const ART = {
  puff: () => ground + `<g transform="translate(50 104) scale(1.22) translate(-50 -104)">${boop()}</g>` +
    `<rect x="46" y="6" width="8" height="8" rx="2" fill="#4aa3ea" ${LINE}/>` + arrow(14, 70, -22, "#4aa3ea") + arrow(86, 70, -22, "#4aa3ea"),
  balloon: () => `<path d="M70 52 Q74 30 72 22" fill="none" stroke="${INK}" stroke-width="2"/>` +
    `<ellipse cx="72" cy="14" rx="11" ry="13" fill="#e8502c" ${LINE}/>` +
    `<g transform="translate(0 -14)">${boop({ sx: 1.1, sy: 1.1 })}</g>` + arrow(18, 70, -28, "#4aa3ea") + ground,
  flat: () => ground + boop({ sx: 1.5, sy: 0.5 }) + `<rect x="40" y="70" width="20" height="8" rx="2" fill="#ffd25e" ${LINE}/>` + motion(20, 88),
  weight: () => ground + `<g transform="translate(-10 0)">${boop()}</g>` +
    `<path d="M49 100 Q60 104 68 98" fill="none" stroke="#6b7680" stroke-width="3" stroke-dasharray="4 3"/>` +
    `<circle cx="76" cy="92" r="12" fill="#2f3438" ${LINE}/>` + arrow(88, 40, 26, INK),
  feather: () => ground + boop() +
    `<path d="M72 8 Q90 22 70 44 Q62 26 72 8 Z" fill="#fffaf0" ${LINE}/><path d="M72 10 L70 44" stroke="${INK}" stroke-width="1.5"/>` + motion(22, 40),
  spring: () => `<g transform="translate(0 -20)">${boop()}</g>` +
    `<path d="M38 88 l24 3 l-24 3 l24 3 l-24 3 l24 3" fill="none" stroke="#4aa3ea" stroke-width="3.5" stroke-linejoin="round"/>` + ground +
    `<path d="M10 70 Q20 40 30 70" fill="none" stroke="#a89a85" stroke-width="2.5" stroke-dasharray="4 4"/>`,
  glue: () => ground + boop() +
    `<path d="M36 70 q-2 10 2 14 q4 -4 2 -14 Z M62 66 q-2 12 2 16 q4 -4 2 -16 Z M48 86 q-2 10 2 16 q4 -6 2 -16 Z" fill="#c4e04a" ${LINE}/>` +
    `<path d="M30 106 q20 -6 40 0" fill="none" stroke="#c4e04a" stroke-width="5" stroke-linecap="round"/>`,
  frost: () => ground + boop({ skin: "#bfe6ff" }) +
    `<path d="M80 18 l0 16 M72 26 l16 0 M74 20 l12 12 M86 20 l-12 12" stroke="#4aa3ea" stroke-width="2.5" stroke-linecap="round"/>` + motion(26, 92),
  wobble: () => ground +
    `<g transform="translate(50 104) skewX(-10) translate(-50 -104)">${boop()}</g>` +
    `<circle cx="44" cy="12" r="6" fill="#d8243a" ${LINE}/>` +
    `<path d="M14 60 q4 -6 8 0 q4 6 8 0 M70 60 q4 -6 8 0 q4 6 8 0" fill="none" stroke="#a89a85" stroke-width="2.5" stroke-linecap="round"/>`,
  shell: () => ground + boop({ skin: "#d9c2a6" }) +
    `<path d="M38 64 L62 64 L62 82 L38 82 Z" fill="#8a9399" ${LINE}/>` +
    `<circle cx="42" cy="68" r="2" fill="${INK}"/><circle cx="58" cy="68" r="2" fill="${INK}"/><circle cx="42" cy="78" r="2" fill="${INK}"/><circle cx="58" cy="78" r="2" fill="${INK}"/>`,
  ironhead: () => ground + boop() +
    `<path d="M32 38 A18 18 0 0 1 68 38 Z" fill="#c9d2da" ${LINE}/><path d="M40 24 l6 -4" stroke="#fff" stroke-width="3" stroke-linecap="round"/>` +
    `<path d="M82 20 l8 -6 M84 30 l10 0 M82 40 l8 6" stroke="${INK}" stroke-width="2.5" stroke-linecap="round"/>`,
  stripes: () => ground + boop({ arms: 1.9, legs: 1.0 }) +
    `<path d="M18 86 l6 -3 M14 80 l6 -3 M82 86 l-6 -3 M86 80 l-6 -3" stroke="#e8502c" stroke-width="3" stroke-linecap="round"/>`,
  flames: () => ground + boop() +
    `<path d="M38 22 Q34 6 44 0 Q44 12 50 6 Q54 14 58 2 Q66 10 62 22 Z" fill="#f47a1c" ${LINE}/>` + motion(26, 60) +
    `<path d="M80 50 l6 6 M86 50 l-6 6" stroke="${"#cf4a2f"}" stroke-width="3" stroke-linecap="round"/>`,
  pillow: () => ground + boop() +
    `<rect x="12" y="58" width="20" height="28" rx="9" fill="#fff" ${LINE}/><rect x="68" y="58" width="20" height="28" rx="9" fill="#fff" ${LINE}/>`,
  pogo: () => `<g transform="translate(0 -18)">${boop()}</g>` +
    `<path d="M30 70 L70 70" stroke="${INK}" stroke-width="4" stroke-linecap="round"/>` +
    `<path d="M50 70 L50 92" stroke="#cf4a2f" stroke-width="5"/><path d="M44 92 l12 3 l-12 3 l12 3 l-12 3" fill="none" stroke="#8a9399" stroke-width="3"/>` + ground +
    arrow(84, 96, -40, "#3f9d62"),
  rocket: () => ground + `<path d="M10 90 Q36 10 62 30" fill="none" stroke="#a89a85" stroke-width="2.5" stroke-dasharray="4 4"/>` +
    `<g transform="translate(22 -10) scale(0.7)">${boop()}</g>` +
    `<path d="M80 46 l-10 -12 l14 -6 Z" fill="#cf4a2f" ${LINE}/><path d="M60 40 L82 26" stroke="#f47a1c" stroke-width="5" stroke-linecap="round"/>` +
    `<path d="M62 30 L92 20" fill="none" stroke="#3f9d62" stroke-width="3" stroke-linecap="round"/><path d="M86 16 L92 20 L86 26" fill="none" stroke="#3f9d62" stroke-width="3" stroke-linecap="round"/>`,
  magnet: () => ground + `<g transform="translate(-14 0)">${boop()}</g>` +
    `<path d="M22 14 a10 10 0 0 0 20 0" fill="none" stroke="#d8243a" stroke-width="7"/>` +
    `<rect x="74" y="56" width="18" height="44" fill="#8a9399" ${LINE}/>` +
    `<path d="M56 50 q8 -4 16 4 M56 62 q8 -2 16 2" fill="none" stroke="#d8243a" stroke-width="2.5" stroke-dasharray="3 3"/>`,
  crown: () => ground + `<g transform="translate(-24 26) scale(0.55)">${boop()}</g>` +
    `<g transform="translate(16 0) scale(0.95)">${boop()}</g>` +
    `<path d="M38 28 l6 -6 l6 4 l6 -6 l6 6 Z" fill="#fff" ${LINE}/>` + `<path d="M28 82 L40 76" stroke="#3f9d62" stroke-width="3" stroke-linecap="round"/>`,
  planet: () => ground + `<g transform="translate(0 -12)">${boop()}</g>` +
    `<circle cx="84" cy="16" r="9" fill="#a58bd6" ${LINE}/><ellipse cx="84" cy="16" rx="15" ry="4" fill="none" stroke="#ffd25e" stroke-width="2.5"/>` +
    `<path d="M14 86 Q30 40 50 30" fill="none" stroke="#a89a85" stroke-width="2.5" stroke-dasharray="4 4"/>`,
  boots: () => ground + boop() +
    `<rect x="32" y="96" width="16" height="10" rx="2" fill="#2f3438" ${LINE}/><rect x="52" y="96" width="16" height="10" rx="2" fill="#2f3438" ${LINE}/>` +
    arrow(86, 30, 40, INK),
  wings: () => `<path d="M38 64 L6 50 L14 76 L36 80 Z M62 64 L94 50 L86 76 L64 80 Z" fill="#c9b6ec" ${LINE}/>` + boop({ arms: 1.2 }) +
    `<path d="M8 100 Q50 84 92 96" fill="none" stroke="#a89a85" stroke-width="2.5" stroke-dasharray="4 4"/>`,
  pinwheel: () => ground + boop() +
    `<path d="M74 40 L74 18" stroke="${INK}" stroke-width="2.5"/><path d="M74 18 l8 -8 l0 8 Z M74 18 l8 8 l-8 0 Z M74 18 l-8 8 l0 -8 Z M74 18 l-8 -8 l8 0 Z" fill="#4aa3ea" ${LINE}/>` +
    `<path d="M4 50 q8 -4 16 0 q8 4 16 0 M4 62 q8 -4 16 0 q8 4 16 0" fill="none" stroke="#4aa3ea" stroke-width="2.5" stroke-linecap="round"/>`,
  ballmark: () => ground + `<g transform="translate(0 -26)">${boop({ ball: true })}</g>` +
    `<path d="M14 100 Q22 20 34 60 Q42 90 50 102" fill="none" stroke="#f47a1c" stroke-width="3" stroke-dasharray="5 4"/>` +
    arrow(84, 76, -50, "#3f9d62"),
  horns: () => ground + `<g transform="translate(-12 0)">${boop({ arms: 0.7 })}</g>` +
    `<path d="M26 26 Q16 10 22 2 Q28 16 34 22 Z M50 22 Q56 16 62 2 Q68 10 58 26 Z" fill="#f2e4c5" ${LINE}/>` +
    `<path d="M74 40 L92 34 L92 100 L74 100 Z" fill="#c2583e" ${LINE}/><path d="M80 50 l6 8 l-4 6 l6 8" fill="none" stroke="${INK}" stroke-width="2.5"/>`,
  snorkel: () => ground + `<g transform="translate(-4 0) scale(1.0)">${boop({ sx: 1.15, sy: 1.1 })}</g>` +
    `<path d="M62 30 L72 30 L72 6" fill="none" stroke="#22b3a6" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>` +
    `<circle cx="84" cy="10" r="5" fill="#bfe6ff" ${LINE}/><circle cx="92" cy="22" r="3.5" fill="#bfe6ff" ${LINE}/>`,
  halo: () => ground + `<g opacity="0.35" transform="translate(16 -4)">${boop()}</g>` + `<g transform="translate(-10 0)">${boop()}</g>` +
    `<ellipse cx="40" cy="6" rx="13" ry="4" fill="none" stroke="#f6b93b" stroke-width="3.5"/>`,
};

/** More pictures (client/src/track_picks.js): {look: (kit) => svg body}. ``kit``: the parts of a picture. */
export function addArt(defs) {
  const kit = { boop, ground, arrow, motion, LINE, INK };
  for (const [k, fn] of Object.entries(defs)) ART[k] = () => fn(kit);
}

/** The picture of a power (its ``look``) as an SVG string. */
export function powerArt(look, cls = "") {
  const draw = ART[look] || (() => ground + boop());
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 110" class="${cls}" aria-hidden="true">${draw()}</svg>`;
}

const TAG_WORD = { break: "Break", reach: "Reach", far: "Far", tough: "Tough" };

function el(doc, tag, cls, text) {
  const e = doc.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function dollars(c) {
  return `$${((Number(c) || 0) / 100).toFixed(2)}`;
}

/**
 * The run's controls. ``send(cmd)``: a command to the server. ``preview(look)``: the look that the
 * player points at on the pick ("" for none). Returns {button, bar, update, keydown, active,
 * blocksCard, looks, triesLine}.
 */
export function createRunUi(doc, { send, preview }) {
  const style = el(doc, "style");
  style.textContent = RUN_CSS;
  doc.head.appendChild(style);

  const button = el(doc, "button", "rg-btn rr-btn");
  button.type = "button";
  button.id = "btn-range-run";
  button.style.pointerEvents = "auto";

  const bar = el(doc, "div", "rr-bar");
  bar.id = "range-run-bar";
  bar.hidden = true;
  const chain = el(doc, "div", "rr-chain");
  const tries = el(doc, "div", "rr-tries");
  const pows = el(doc, "div", "rr-pows");
  bar.append(chain, tries, pows);

  const startPanel = el(doc, "div", "rr-panel");
  startPanel.id = "range-run-start";
  startPanel.hidden = true;
  const pickPanel = el(doc, "div", "rr-panel");
  pickPanel.id = "range-run-pick";
  pickPanel.hidden = true;
  const overPanel = el(doc, "div", "rr-panel");
  overPanel.id = "range-run-over";
  overPanel.hidden = true;
  const leavePanel = el(doc, "div", "rr-panel");
  leavePanel.id = "range-run-leave";
  leavePanel.hidden = true;
  doc.body.append(startPanel, pickPanel, overPanel, leavePanel);

  let rm = { state: "off", meta: {} };
  let ctx = { on: false, phase: "off", top: 80, line: "" };
  let pickKey = "";
  let overKey = "";

  const active = () => rm.state === "play" || rm.state === "pick" || rm.state === "over";

  function actionBtn(text, key, primary, fn) {
    const b = el(doc, "button", `rg-btn${primary ? " primary" : ""}`);
    b.type = "button";
    b.append(text, el(doc, "kbd", "", key));
    b.addEventListener("click", fn);
    return b;
  }

  function start() {
    startPanel.hidden = true;
    send({ cmd: "range_run", op: "start" });
  }

  function renderStart() {
    startPanel.textContent = "";
    const m = rm.meta || {};
    startPanel.append(el(doc, "h2", "", "A run"));
    startPanel.append(el(doc, "p", "rr-sub", "Six challenges in a row. Powers change Boop. They stack."));
    const ul = el(doc, "ul", "rr-lines");
    const li = (n, t) => {
      const x = el(doc, "li");
      x.append(el(doc, "b", "", n), t);
      return x;
    };
    ul.append(
      li("1", "Clear a challenge: pick one of three powers."),
      li("2", "Three misses at one challenge end the run."),
      li("3", "The run pays by how far you get. Good runs add new powers."),
    );
    startPanel.append(ul);
    const row = el(doc, "div", "rr-row");
    for (const look of ["balloon", "spring", "flat", "weight", "wings"]) {
      const c = el(doc, "span", "rr-chip");
      c.innerHTML = powerArt(look);
      row.append(c);
    }
    startPanel.append(row);
    const st = el(doc, "div", "rr-stats");
    st.append(
      el(doc, "span", "", `Best run: ${Number(m.best) || 0} of 6`),
      el(doc, "span", "", `Powers: ${Number(rm.pool) || 0} of ${Number(rm.pool_max) || 0}`),
    );
    if (m.start_pick) st.append(el(doc, "span", "", "A free pick at the start"));
    startPanel.append(st);
    const act = el(doc, "div", "rr-actions");
    act.append(
      actionBtn("Not now", "Esc", false, () => (startPanel.hidden = true)),
      actionBtn("Start the run", "Enter", true, start),
    );
    startPanel.append(act);
  }

  function pick(i) {
    const p = (rm.offer || [])[i];
    if (!p) return;
    preview("");
    pickPanel.hidden = true;
    send({ cmd: "range_run", op: "pick", id: p.id });
  }

  function renderPick() {
    const key = JSON.stringify([rm.index, rm.offer?.map((p) => p.id), rm.offer_start]);
    if (key === pickKey) return;
    pickKey = key;
    pickPanel.textContent = "";
    const next = (rm.chain || [])[rm.offer_start ? 0 : rm.index + 1];
    pickPanel.append(el(doc, "h2", "", rm.offer_start ? "Pick a power to start" : "Cleared! Pick a power"));
    const left = (rm.count || 6) - (rm.cleared || 0);
    pickPanel.append(el(doc, "p", "rr-sub", next ? `${left} to go. It stays for the whole run.` : "It stays for the whole run."));
    const cards = el(doc, "div", "rr-cards");
    (rm.offer || []).forEach((p, i) => {
      const c = el(doc, "button", "rr-card");
      c.type = "button";
      c.id = `btn-run-pick-${i + 1}`;
      c.innerHTML = powerArt(p.look);
      c.append(el(doc, "kbd", "", String(i + 1)), el(doc, "div", "rr-name", p.name), el(doc, "div", "rr-words", p.words));
      const tags = el(doc, "div", "rr-tags");
      for (const t of p.tags || []) {
        const bad = t.startsWith("-");
        const w = TAG_WORD[bad ? t.slice(1) : t];
        if (w) tags.append(el(doc, "span", `rr-tag${bad ? " bad" : ""}`, `${bad ? "−" : "+"} ${w}`));
      }
      c.append(tags);
      // A pair with a power that he has: its name (the pair does what neither does alone)
      for (const name of p.pairs || []) c.append(el(doc, "div", "rr-pair", `Pair: ${name}`));
      c.addEventListener("click", () => pick(i));
      c.addEventListener("pointerenter", () => preview(p.look));
      c.addEventListener("pointerleave", () => preview(""));
      c.addEventListener("focus", () => preview(p.look));
      cards.append(c);
    });
    pickPanel.append(cards);
  }

  function renderOver() {
    const key = JSON.stringify([rm.meta?.runs, rm.state]);
    if (key === overKey) return;
    overKey = key;
    overPanel.textContent = "";
    overPanel.append(el(doc, "h2", "", rm.won ? "Run won!" : "Run over"));
    const name = rm.name && rm.name !== "Plain" ? `The ${rm.name} Boop` : "A plain Boop";
    overPanel.append(el(doc, "p", "rr-sub", rm.won ? name : `${name}. ${ctx.line || ""}`.trim()));
    overPanel.append(el(doc, "div", "rr-big", `Cleared ${rm.cleared || 0} of ${rm.count || 6}`));
    if ((rm.powers || []).length) {
      const row = el(doc, "div", "rr-row");
      for (const p of rm.powers) {
        const c = el(doc, "span", "rr-chip");
        c.title = p.name;
        c.innerHTML = powerArt(p.look);
        row.append(c);
      }
      for (const cb of rm.combos || []) row.append(el(doc, "span", "rr-combo", cb.name));
      overPanel.append(row);
    }
    if (rm.pay_cents > 0) overPanel.append(el(doc, "div", "rr-pay", `+${dollars(rm.pay_cents)}`));
    if ((rm.new_powers || []).length) {
      overPanel.append(el(doc, "p", "rr-sub", "New powers for the next runs:"));
      const row = el(doc, "div", "rr-row");
      for (const p of rm.new_powers) {
        const c = el(doc, "span", "rr-chip");
        c.title = p.name;
        c.innerHTML = powerArt(p.look);
        row.append(c, el(doc, "b", "", p.name));
      }
      overPanel.append(row);
    }
    const m = rm.meta || {};
    const st = el(doc, "div", "rr-stats");
    st.append(el(doc, "span", "", `Best run: ${Number(m.best) || 0} of 6`), el(doc, "span", "", `Runs: ${Number(m.runs) || 0}`));
    overPanel.append(st);
    const act = el(doc, "div", "rr-actions");
    act.append(
      actionBtn("Back to the Range", "Esc", false, () => send({ cmd: "range_run", op: "close" })),
      actionBtn("New run", "Enter", true, () => send({ cmd: "range_run", op: "start" })),
    );
    overPanel.append(act);
  }

  function renderLeave() {
    leavePanel.textContent = "";
    leavePanel.append(el(doc, "h2", "", "Leave this run?"));
    leavePanel.append(el(doc, "p", "rr-sub", "The run ends here. It pays what you cleared."));
    const act = el(doc, "div", "rr-actions");
    act.append(
      actionBtn("Stay", "Esc", false, () => (leavePanel.hidden = true)),
      actionBtn("Leave the run", "Enter", true, () => {
        leavePanel.hidden = true;
        send({ cmd: "range_run", op: "quit" });
      }),
    );
    leavePanel.append(act);
  }

  function renderBar() {
    chain.textContent = "";
    (rm.chain || []).forEach((c, i) => {
      const d = el(doc, "span", `rr-dot t${c.tier}${c.kind === "far" ? " far" : ""}`);
      if (i < (rm.cleared || 0)) d.classList.add("done");
      else if (i === rm.index && rm.state === "play") d.classList.add("now");
      chain.append(d);
    });
    chain.title = `Challenge ${Math.min(rm.count || 6, (rm.index || 0) + 1)} of ${rm.count || 6}`;
    tries.textContent = "";
    const tl = Number(rm.tries_left) || 0;
    const tm = Number(rm.tries_max) || 3;
    for (let i = 0; i < tm; i++) tries.append(el(doc, "span", `rr-try${i < tl ? "" : " used"}`));
    tries.title = `${tl} ${tl === 1 ? "try" : "tries"} left`;
    tries.hidden = rm.state !== "play";
    pows.textContent = "";
    for (const p of rm.powers || []) {
      const c = el(doc, "span", "rr-chip");
      c.title = `${p.name}: ${p.words}`;
      c.innerHTML = powerArt(p.look);
      pows.append(c);
    }
    for (const cb of rm.combos || []) {
      const c = el(doc, "span", "rr-combo", cb.name);
      c.title = cb.words;
      pows.append(c);
    }
  }

  function place(panel) {
    panel.style.top = `${Math.round(ctx.top + 12)}px`;
  }

  /** Each scene: ``r`` SCENE.range.runmode; ``c`` {on, phase, top (the band's foot, px), line (the card's line)}. */
  function update(r, c) {
    rm = r && typeof r === "object" ? r : { state: "off", meta: {} };
    ctx = { ...ctx, ...c };
    const on = ctx.on;
    const atRest = ctx.phase === "room" || ctx.phase === "tally";
    button.hidden = !on || !atRest || rm.state === "over" || rm.state === "pick";
    button.textContent = "";
    if (active()) button.append("Leave run");
    else button.append("Run ›");
    button.classList.toggle("primary", !active());
    button.classList.toggle("rr-new", !active() && !(Number(rm.meta?.runs) > 0));
    bar.hidden = !on || !active();
    if (!bar.hidden) renderBar();
    [startPanel, pickPanel, overPanel, leavePanel].forEach(place);
    if (!on || active()) startPanel.hidden = true;
    if (!on || rm.state !== "play") leavePanel.hidden = true;
    const showPick = on && rm.state === "pick" && ctx.phase !== "flight";
    pickPanel.hidden = !showPick;
    if (showPick) renderPick();
    else pickKey = "";
    const showOver = on && rm.state === "over" && ctx.phase !== "flight";
    overPanel.hidden = !showOver;
    if (showOver) renderOver();
    else overKey = "";
  }

  button.addEventListener("click", () => {
    if (active()) {
      if (rm.state !== "play") return;
      renderLeave();
      leavePanel.hidden = !leavePanel.hidden;
      return;
    }
    renderStart();
    startPanel.hidden = !startPanel.hidden;
  });

  /** The run's keys first (a panel has the keys while it shows). True: the key was the run's. */
  function keydown(ev) {
    const code = ev.code;
    const plain = !ev.ctrlKey && !ev.metaKey && !ev.altKey;
    const take = () => {
      ev.preventDefault();
      ev.stopPropagation();
      return true;
    };
    if (!startPanel.hidden) {
      if (code === "Escape") {
        startPanel.hidden = true;
        return take();
      }
      if (code === "Enter" || code === "Space") {
        if (!ev.repeat) start();
        return take();
      }
      return code === "Tab" ? false : take();
    }
    if (!leavePanel.hidden) {
      if (code === "Escape") leavePanel.hidden = true;
      else if (code === "Enter" && !ev.repeat) {
        leavePanel.hidden = true;
        send({ cmd: "range_run", op: "quit" });
      }
      return take();
    }
    if (!pickPanel.hidden) {
      if (code === "KeyV" || code === "Tab") return false; // the replay and the overview still work
      const i = { Digit1: 0, Digit2: 1, Digit3: 2, Numpad1: 0, Numpad2: 1, Numpad3: 2 }[code];
      if (i != null && plain && !ev.repeat) pick(i);
      return take();
    }
    if (!overPanel.hidden) {
      if (code === "KeyV" || code === "Tab") return false;
      if (code === "Escape" && !ev.repeat) send({ cmd: "range_run", op: "close" });
      else if ((code === "Enter" || code === "Space") && !ev.repeat) send({ cmd: "range_run", op: "start" });
      return take();
    }
    return false;
  }

  return {
    button,
    bar,
    update,
    keydown,
    /** A run is on (play, pick or over). */
    active,
    state: () => rm.state,
    /** The run card waits: the pick or the end panel shows in its place. */
    blocksCard: () => rm.state === "pick" || rm.state === "over",
    /** The looks of his powers (the marks on his body). */
    looks: () => (active() ? (rm.powers || []).map((p) => p.look) : []),
    /** The challenge now: {name, goal_text, kind, goal} or null; its place in the chain. */
    challenge: () => (active() ? rm.challenge || null : null),
    index: () => Number(rm.index) || 0,
    count: () => Number(rm.count) || 6,
    triesLeft: () => Number(rm.tries_left) || 0,
    /** A panel of the run shows now (the page holds its pan and its card keys). */
    panelOpen: () => !startPanel.hidden || !pickPanel.hidden || !overPanel.hidden || !leavePanel.hidden,
    meta: () => rm.meta || null,
  };
}

