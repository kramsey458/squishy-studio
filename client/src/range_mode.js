/**
 * The Range in the page (docs/GAME.md "The Range", docs/PROTOCOL.md section 10).
 *
 * - One button enters the Range and leaves it. The sandbox stays as it is.
 * - In the room: fling Boop out through the open right wall with any toy.
 * - In flight: hold a finger anywhere (or Space) = spread, let go = tuck.
 *   These touches go to the Range, not to the toys.
 * - End of run: a tally with the best of each measure. "Again" puts Boop back
 *   in the room. "Build" places a fan or a bouncer on the range.
 * - Cameras: the side scroll (client/src/range_camera.js). The experimental
 *   views (Behind Boop, Boop's eyes) are off by default, in the Settings group
 *   "Experimental views", and Reduced Motion turns them off.
 * - Hooks: window.__squishyRange (tests, and onRunEnd for the economy).
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { EVENT_TYPE } from "./protocol.js";
import { ChaseCamera, SideScrollCamera, VIEW_LABELS, nextView } from "./range_camera.js";
import { RangeView } from "./range_view.js";
import { FlightGesture } from "./range_gesture.js";

const STORE_KEY = "squishy.range.v1";
const VIEWS_KEY = "squishy.range.views.v1";
const FAR_M = 1500;
const SAMPLE_CAP = 20000;

export const MEASURE_LABELS = Object.freeze({
  distance_m: ["Distance", "m", 1],
  max_height_m: ["Highest", "m", 1],
  top_speed_mps: ["Top speed", "m/s", 1],
  air_time_s: ["Air time", "s", 1],
  bounces: ["Bounces", "", 0],
  peak_force_n: ["Hardest hit", "N", 0],
});

const CSS = `
body.rg-on .ramp-strip,body.rg-on #first-play-guide,body.rg-on #tool-hint-pill,body.rg-on .econ-pops{display:none !important}
.rg-btn{pointer-events:auto;min-height:44px;min-width:44px;padding:8px 14px;border-radius:999px;
border:1px solid rgba(24,34,52,0.16);background:rgba(255,255,255,0.95);color:#182234;
font:600 14px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;box-shadow:0 4px 14px rgba(24,34,52,0.14);cursor:pointer}
.rg-btn.primary{background:#1d4ed8;color:#fff;border-color:#1d4ed8}
.rg-btn.on{background:#182234;color:#fff;border-color:#182234}
.rg-btn[hidden],.rg-card[hidden],.rg-pill[hidden],.rg-live[hidden],.rg-col[hidden],.rg-ptr[hidden]{display:none}
.rg-col{position:fixed;left:10px;z-index:14;display:flex;flex-direction:column;align-items:flex-start;gap:8px;pointer-events:none}
.rg-live{position:fixed;left:0;right:0;margin:0 auto;width:max-content;z-index:13;pointer-events:none;text-align:center;
color:#111827;text-shadow:0 1px 0 rgba(255,255,255,0.8)}
.rg-live .rg-dist{font:800 34px/1 system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
.rg-live .rg-sub{font:600 13px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums;color:#374151}
.rg-pill{position:fixed;left:0;right:0;margin:0 auto;width:max-content;z-index:13;pointer-events:none;max-width:calc(100vw - 32px);box-sizing:border-box;
padding:8px 14px;border-radius:999px;background:rgba(17,24,39,0.82);color:#fff;
font:600 14px/1.25 system-ui,-apple-system,"Segoe UI",sans-serif;text-align:center}
.rg-card{position:fixed;left:50%;bottom:max(84px,10vh);transform:translateX(-50%);z-index:20;pointer-events:auto;
max-height:calc(100vh - 120px);overflow-y:auto;box-sizing:border-box;
width:min(380px,calc(100vw - 32px));padding:16px;border-radius:16px;background:rgba(255,255,255,0.97);color:#111827;
box-shadow:0 12px 40px rgba(17,24,39,0.25);font:500 14px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif}
.rg-hero{text-align:center;margin:0 0 10px}
.rg-hero .n{font:800 56px/1 system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums;letter-spacing:-1px}
.rg-hero .u{font:800 24px/1 system-ui,-apple-system,"Segoe UI",sans-serif;margin-left:4px}
.rg-hero .b{margin-top:4px;font:700 14px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;color:#6b7280}
.rg-hero .b.new{color:#15803d}
.rg-build{position:fixed;left:0;right:0;margin:0 auto;width:max-content;max-width:calc(100vw - 24px);box-sizing:border-box;z-index:15;display:flex;gap:8px;flex-wrap:wrap;justify-content:center;
pointer-events:auto;padding:8px;border-radius:999px;background:rgba(255,255,255,0.9);box-shadow:0 4px 14px rgba(24,34,52,0.14)}
.rg-build[hidden]{display:none}
.rg-ptr{position:fixed;z-index:13;pointer-events:none;padding:6px 10px;border-radius:999px;background:rgba(255,255,255,0.94);
color:#182234;font:700 13px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;box-shadow:0 2px 8px rgba(24,34,52,0.16)}
.rg-sling{position:fixed;left:0;top:0;width:100vw;height:100vh;z-index:12;pointer-events:none}
.rg-lv{display:flex;align-items:center;gap:8px;margin:6px 0}
.rg-lv .t{flex:1;font-size:13px}
.rg-lv .u{display:block;color:#6b7280;font-size:11px}
.rg-lv button{min-width:34px;min-height:34px;border-radius:10px;border:1px solid #d1d5db;background:#fff;font:800 16px/1 system-ui,sans-serif}
.rg-lv .n{min-width:22px;text-align:center;font-weight:800;font-variant-numeric:tabular-nums}
.rg-paybuy{display:flex;align-items:center;gap:10px;margin:0 0 12px;padding:8px 10px;border-radius:12px;background:#f3f4f6}
.rg-paybuy .p{flex:1;min-width:0}
.rg-paybuy .p b{display:block;font:800 20px/1.15 system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums;color:#065f46}
.rg-paybuy .p span{display:block;font:600 12px/1.25 system-ui,sans-serif;color:#6b7280;font-variant-numeric:tabular-nums}
.rg-paybuy .rg-btn{max-width:62%;white-space:normal;line-height:1.2;text-align:center}
.rg-paybuy .rg-btn:disabled{opacity:0.5;cursor:default}
.rg-paybuy .rg-btn small{display:block;font-weight:600;font-size:12px;opacity:0.85}
.rg-again{width:100%;min-height:52px;font-size:18px}
@media (max-height:460px){.rg-card{bottom:12px;padding:10px 14px}.rg-hero{margin:0 0 6px}.rg-hero .n{font-size:40px}.rg-paybuy{margin:0 0 8px}.rg-again{min-height:46px}}
.rg-live .rg-puffs{font:800 18px/1 system-ui,sans-serif;letter-spacing:4px;color:#1d4ed8;min-height:18px}
.rg-warn{margin:4px 0 6px;padding:8px;border-radius:8px;background:#fef3c7;color:#78350f;font-size:12px;line-height:1.35}
`;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function loadJson(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? { ...fallback, ...JSON.parse(raw) } : { ...fallback };
  } catch {
    return { ...fallback };
  }
}

function saveJson(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // storage may be blocked: the Range still works for this visit
  }
}

export function formatMeasure(name, value) {
  const spec = MEASURE_LABELS[name];
  if (!spec || !Number.isFinite(value)) return "–";
  const [, unit, digits] = spec;
  const num = name === "peak_force_n" && value >= 1000 ? `${(value / 1000).toFixed(1)} k` : value.toFixed(digits);
  return unit ? `${num}${name === "peak_force_n" && value >= 1000 ? "N" : ` ${unit}`}` : num;
}

/**
 * @param {{connection: any, state: any, scene: import("./scene.js").StudioScene, hud: any, canvas: HTMLCanvasElement}} deps
 */
export function mountRange({ connection, state, scene, hud, canvas }) {
  const view = new RangeView(scene);
  const side = new SideScrollCamera();
  const chase = new ChaseCamera();
  const runEndListeners = new Set();
  const store = loadJson(STORE_KEY, { objects: [], best: {} });
  const viewPrefs = loadJson(VIEWS_KEY, { experimental: false, eyesRaw: false });

  const s = {
    on: false,
    phase: "off",
    hold: false,
    objects: [],
    best: {},
    lastRun: null,
    lastRunId: -1,
    tallyShownId: -1,
    view: "side", // side | behind | eyes  (sandbox: room | behind | eyes)
    sandboxView: "room",
    build: null, // null | "fan" | "bouncer" | "remove"
    restored: false,
    openX: scene.roomMax[0],
    pointers: new Set(),
    keyHold: false,
    lastMs: 0,
    com: [0, 0, 0],
    vel: [0, 0, 0],
    hasCom: false,
    base: null, // {pos, target, viewW, viewH, cx, cy}
    cam: { pos: [0, 0, 0], target: [0, 0, 0], up: [0, 1, 0] },
    overrideOn: false,
    buildPan: 0,
    sideSaved: null,
    samples: [],
    sampling: false,
    againAtMs: -1,
    againMs: [],
    liveMax: { h: 0, v: 0 },
    levels: { levels: {}, launch_speed_max_mps: 12 },
    eco: null, // SCENE.economy.range: the kit, the walls, the next buys, the last run's pay
    money: 0, // cents
    wallsBroken: 0, // the physics' count (a wall can break mid-flight)
    puffsLeft: 0,
    walls: [], // HELLO.range.walls
    gesture: new FlightGesture(),
    payShown: { id: -1, t0: 0 },
    wallHint: null, // {text, until}: a broken wall's hint in the edge pill until that run
    sling: null, // {id, x, y}: a pull in progress (screen px)
    voidUntil: 0,
    bestAtStart: 0,
    passedBest: false,
  };

  // ---- DOM ------------------------------------------------------------------
  const style = el("style");
  style.textContent = CSS;
  document.head.appendChild(style);

  const col = el("div", "rg-col");
  const modeBtn = el("button", "rg-btn", "The Range ›");
  modeBtn.type = "button";
  modeBtn.id = "btn-range";
  modeBtn.title = "Fling Boop out of the room for distance";
  const endBtn = el("button", "rg-btn", "End run");
  endBtn.type = "button";
  endBtn.id = "btn-range-end";
  endBtn.hidden = true;
  const buildBtn = el("button", "rg-btn", "Build");
  buildBtn.type = "button";
  buildBtn.id = "btn-range-build";
  buildBtn.title = "Place a fan or a bouncer on the range";
  buildBtn.hidden = true;
  const viewBtn = el("button", "rg-btn", VIEW_LABELS.side);
  viewBtn.type = "button";
  viewBtn.id = "btn-range-view";
  viewBtn.title = "Change the view (experimental)";
  viewBtn.hidden = true;
  col.append(modeBtn, endBtn, buildBtn, viewBtn);

  const live = el("div", "rg-live");
  live.hidden = true;
  const liveDist = el("div", "rg-dist", "0.0 m");
  const liveSub = el("div", "rg-sub", "");
  const livePuffs = el("div", "rg-puffs", "");
  live.append(liveDist, liveSub, livePuffs);

  const pill = el("div", "rg-pill", "");
  pill.hidden = true;
  pill.setAttribute("role", "status");
  pill.setAttribute("aria-live", "polite");

  const ptr = el("div", "rg-ptr", "");
  ptr.hidden = true;

  const card = el("div", "rg-card");
  card.hidden = true;
  card.setAttribute("role", "dialog");
  card.setAttribute("aria-label", "Run result");
  // The run card has three items: (1) the distance with the best, (2) the pay with the next buy as
  // one tap, (3) "Again", always at the same place (docs/GAME.md §11.3).
  const hero = el("div", "rg-hero");
  const payBuy = el("div", "rg-paybuy");
  const payText = el("div", "p");
  const paySum = el("b", "", "");
  const payWallet = el("span", "", "");
  payText.append(paySum, payWallet);
  const buyBtn = el("button", "rg-btn primary", "");
  buyBtn.type = "button";
  buyBtn.id = "btn-range-buy";
  payBuy.append(payText, buyBtn);
  const againBtn = el("button", "rg-btn primary rg-again", "Again");
  againBtn.type = "button";
  againBtn.id = "btn-range-again";
  card.append(hero, payBuy, againBtn);

  const buildBar = el("div", "rg-build");
  buildBar.hidden = true;
  const bFan = el("button", "rg-btn", "Fan");
  const bBounce = el("button", "rg-btn", "Bouncer");
  const bRemove = el("button", "rg-btn", "Remove");
  const bDone = el("button", "rg-btn primary", "Done");
  for (const [b, id] of [
    [bFan, "btn-range-fan"],
    [bBounce, "btn-range-bouncer"],
    [bRemove, "btn-range-remove"],
    [bDone, "btn-range-done"],
  ]) {
    b.type = "button";
    b.id = id;
    buildBar.appendChild(b);
  }

  const slingCanvas = el("canvas", "rg-sling");
  slingCanvas.hidden = true;
  document.body.append(slingCanvas, col, live, pill, ptr, card, buildBar);

  // Settings group "Experimental views": the smallest edit, added from here.
  const settingsPanel = document.getElementById("settings-panel");
  const group = el("div", "setting-group");
  group.id = "settings-experimental-views";
  const head = el("div", "setting-label-row");
  head.appendChild(el("span", "setting-label", "Experimental views"));
  const warn = el(
    "div",
    "rg-warn",
    "These views move the camera with Boop. They can cause motion sickness. Stop and turn them off if you feel unwell."
  );
  const row1 = el("div", "setting-toggle-row");
  const lab1 = el("label", "setting-label", "Behind Boop and Boop's eyes");
  lab1.htmlFor = "set-exp-views";
  const chk1 = el("input", "setting-checkbox");
  chk1.type = "checkbox";
  chk1.id = "set-exp-views";
  row1.append(lab1, chk1);
  const row2 = el("div", "setting-toggle-row");
  const lab2 = el("label", "setting-label", "Boop's eyes: raw (no level horizon)");
  lab2.htmlFor = "set-exp-eyes-raw";
  const chk2 = el("input", "setting-checkbox");
  chk2.type = "checkbox";
  chk2.id = "set-exp-eyes-raw";
  row2.append(lab2, chk2);
  const lockNote = el("div", "setting-help-note", "Off while Reduced Motion is on.");
  group.append(head, warn, row1, row2, lockNote);
  if (settingsPanel) settingsPanel.appendChild(group);

  // Settings group "Range kit (test)": sets the kit by level for a test (the economy sets it again
  // at the next buy or wall)
  const lvGroup = el("div", "setting-group");
  lvGroup.id = "settings-range-upgrades";
  const lvHead = el("div", "setting-label-row");
  lvHead.appendChild(el("span", "setting-label", "Range kit (test)"));
  lvGroup.appendChild(lvHead);
  const lvRows = {};
  for (const [key, name] of [
    ["sling", "Sling"],
    ["skin", "Skin"],
    ["bounce", "Bounce"],
    ["puff_count", "Puffs"],
    ["puff_power", "Puff power"],
  ]) {
    const row = el("div", "rg-lv");
    const tt = el("span", "t", name);
    const u = el("span", "u", "");
    tt.appendChild(u);
    const minus = el("button", "", "−");
    minus.type = "button";
    minus.id = `rg-lv-${key}-down`;
    const n = el("span", "n", "0");
    const plus = el("button", "", "+");
    plus.type = "button";
    plus.id = `rg-lv-${key}-up`;
    const lv = () => Number(s.levels.levels?.[key] ?? 0);
    minus.addEventListener("click", () => send({ cmd: "range_levels", [key]: lv() - 1 }));
    plus.addEventListener("click", () => send({ cmd: "range_levels", [key]: lv() + 1 }));
    row.append(tt, minus, n, plus);
    lvGroup.appendChild(row);
    lvRows[key] = { n, u };
  }
  if (settingsPanel) settingsPanel.appendChild(lvGroup);

  function renderLevels() {
    const L = s.levels;
    const set = (k, unit) => {
      if (!lvRows[k]) return;
      lvRows[k].n.textContent = String(L.levels?.[k] ?? 0);
      lvRows[k].u.textContent = unit;
    };
    const kn = Number.isFinite(L.band_force_n) ? `${(L.band_force_n / 1000).toFixed(1)} kN band · ` : "";
    set("sling", `${kn}${Number(L.launch_speed_max_mps || 12).toFixed(0)} m/s at full pull`);
    set("skin", `${Number(L.glide_area_m2 || 0.18).toFixed(2)} m² skin · lift ${Number(L.glide_lift_to_drag || 5).toFixed(1)}× its drag`);
    set("bounce", `gives back ${Math.round(100 * (L.lane_spring_share || 0))} % of a hit's lost speed`);
    set("puff_count", `${Number(L.puffs || 0)} in each flight`);
    set("puff_power", `${Number(L.puff_mps || 0)} m/s each`);
  }
  renderLevels();

  // ---- Helpers ----------------------------------------------------------------
  function send(payload) {
    return connection.sendCommand(payload).catch(() => {});
  }

  function reducedMotion() {
    return Boolean(scene.feelSettings?.reducedMotion);
  }

  function experimentalAllowed() {
    return viewPrefs.experimental && !reducedMotion();
  }

  function layout() {
    const top = document.querySelector(".hud-top");
    const bottom = document.querySelector(".hud-bottom");
    let topY = top ? Math.max(0, top.getBoundingClientRect().bottom) : 0;
    // Below the first-play guide while it shows (it sits under the top bar)
    const guide = document.getElementById("first-play-guide");
    if (guide && !guide.classList.contains("hidden")) {
      const g = guide.getBoundingClientRect();
      if (g.height > 0) topY = Math.max(topY, g.bottom);
    }
    const botY = bottom ? bottom.getBoundingClientRect().top : window.innerHeight;
    col.style.top = `${Math.round(topY + 10)}px`;
    live.style.top = `${Math.round(topY + 8)}px`;
    pill.style.bottom = `${Math.round(window.innerHeight - botY + 10)}px`;
    buildBar.style.bottom = `${Math.round(window.innerHeight - botY + 64)}px`;
  }

  function setPill(text) {
    if (!text) {
      pill.hidden = true;
      return;
    }
    if (pill.textContent !== text) pill.textContent = text;
    pill.hidden = false;
  }

  /** The base pose: the room fit, and the size of the view at Boop's depth. */
  function captureBase() {
    scene.framing?.resetToFit("range");
    const cam = scene.camera;
    cam.updateMatrixWorld();
    const hit = (nx, ny) => {
      const v = new THREE.Vector3(nx, ny, 0.5).unproject(cam);
      const o = cam.position;
      const d = v.sub(o).normalize();
      if (Math.abs(d.z) < 1e-6) return null;
      const t = (0 - o.z) / d.z;
      return [o.x + d.x * t, o.y + d.y * t];
    };
    const l = hit(-1, 0);
    const r = hit(1, 0);
    const b = hit(0, -1);
    const t = hit(0, 1);
    const c = hit(0, 0);
    s.base = {
      pos: [scene.camPos.x, scene.camPos.y, scene.camPos.z],
      target: [scene.camTarget.x, scene.camTarget.y, scene.camTarget.z],
      viewW: l && r ? Math.abs(r[0] - l[0]) : 3,
      viewH: b && t ? Math.abs(t[1] - b[1]) : 2,
      cx: c ? c[0] : 0,
      cy: c ? c[1] : 0.6,
    };
    side.reset(s.base.viewW, s.base.viewH);
  }

  const override = {
    apply(camera) {
      if (!s.overrideOn) return false;
      camera.up.set(s.cam.up[0], s.cam.up[1], s.cam.up[2]);
      camera.position.set(s.cam.pos[0], s.cam.pos[1], s.cam.pos[2]);
      camera.lookAt(s.cam.target[0], s.cam.target[1], s.cam.target[2]);
      if (camera.far !== FAR_M) {
        camera.far = FAR_M;
        camera.updateProjectionMatrix();
      }
      return true;
    },
  };

  function setOverride(on) {
    if (on === s.overrideOn) return;
    s.overrideOn = on;
    if (on) {
      scene.cameraOverride = override;
      scene.framing?._setArrow?.(null);
      scene.framing?._setFind?.(false);
    } else {
      scene.cameraOverride = null;
      scene.camera.up.set(0, 1, 0);
      scene.framing?.resetToFit("range_off");
    }
  }

  function currentView() {
    if (!experimentalAllowed()) return s.on ? "side" : "room";
    return s.on ? s.view : s.sandboxView;
  }

  function refreshViewButton() {
    const allowed = experimentalAllowed();
    viewBtn.hidden = !allowed;
    const v = currentView();
    viewBtn.textContent = `View: ${VIEW_LABELS[v]}`;
    chk1.checked = viewPrefs.experimental && !reducedMotion();
    chk1.disabled = reducedMotion();
    chk2.checked = viewPrefs.eyesRaw;
    chk2.disabled = reducedMotion() || !viewPrefs.experimental;
    lockNote.hidden = !reducedMotion();
  }

  const money = (cents) => `$${(Number(cents || 0) / 100).toFixed(2)}`;

  /** The wall that stands next (or null): {name, at_m, need_n, best_n}. */
  function nextWall() {
    const broken = Math.max(s.wallsBroken, Number(s.eco?.walls_broken || 0));
    const w = s.walls[broken];
    if (!w) return null;
    const ew = s.eco?.walls?.[broken];
    return { ...w, best_n: Number(ew?.best_n || 0) };
  }

  function puffMax() {
    return Number(s.levels?.puffs || 0);
  }

  function renderTally() {
    const run = s.lastRun;
    if (!run) return;
    const num = s.eco?.last?.run ?? run.id;
    // (1) The distance, big, and the best
    const newBest = new Set(run.records || []);
    hero.textContent = "";
    const d = run.measures?.distance_m;
    const n = el("span", "n", Number.isFinite(d) ? d.toFixed(1) : "-");
    const u = el("span", "u", "m");
    const hb = el(
      "div",
      newBest.has("distance_m") ? "b new" : "b",
      newBest.has("distance_m") ? "New best!" : `best ${formatMeasure("distance_m", s.best?.distance_m)}`
    );
    hero.append(n, u, hb);
    // (2) The pay counts up (update() moves it) beside the next buy; (3) "Again"
    if (s.payShown.id !== num) s.payShown = { id: num, t0: performance.now() };
    renderBuy();
  }

  /** The next buy as one tap: the cheapest open tier, or how many runs until it is paid. */
  function renderBuy() {
    const row = (s.eco?.next || [])[0];
    buyBtn.textContent = "";
    buyBtn.dataset.key = row?.key || "";
    if (!row) {
      buyBtn.disabled = true;
      buyBtn.append("All bought");
      return;
    }
    const have = s.money / 100;
    const can = have + 1e-9 >= row.price;
    const perRun = Math.max(1, Number(s.eco?.last?.total_cents || 0) / 100);
    const runs = Math.max(1, Math.ceil((row.price - have) / perRun));
    const price = `$${Number(row.price).toFixed(0)}`;
    buyBtn.disabled = !can;
    buyBtn.append(`${row.name} ${row.next}`, el("small", "", can ? `${price} · tap to buy` : `${price} · ${runs} run${runs === 1 ? "" : "s"}`));
  }

  function renderTotal(nowMs) {
    const last = s.eco?.last;
    if (!last || card.hidden) return;
    const k = Math.min(1, (nowMs - s.payShown.t0) / 700);
    const ease = 1 - (1 - k) * (1 - k);
    paySum.textContent = `+${money(Math.round(Number(last.total_cents || 0) * ease))}`;
    payWallet.textContent = `wallet ${money(s.money)}`;
  }

  function showTally(on) {
    card.hidden = !on;
    if (on) renderTally();
  }

  function saveStore() {
    store.objects = s.objects.map((o) => ({ kind: o.kind, x: o.x }));
    store.best = { ...s.best };
    saveJson(STORE_KEY, store);
  }

  function setBuild(kind) {
    const was = s.build;
    s.build = kind;
    buildBar.hidden = kind == null;
    for (const [b, k] of [
      [bFan, "fan"],
      [bBounce, "bouncer"],
      [bRemove, "remove"],
    ]) {
      b.classList.toggle("on", kind === k);
    }
    if (kind != null && was == null) {
      s.sideSaved = { x: side.state.x, y: side.state.y };
      s.buildPan = Math.max(6, side.state.x);
      showTally(false);
    }
    if (kind == null && was != null) {
      s.sideSaved = null;
      if (s.phase === "tally") showTally(true);
    }
    refreshUi();
  }

  function refreshUi() {
    layout();
    modeBtn.textContent = s.on ? "Leave Range" : "The Range ›";
    modeBtn.classList.toggle("on", s.on);
    // The Range shows only its own things: the room's goal list and first-play hints wait in the room.
    document.body.classList.toggle("rg-on", s.on);
    endBtn.hidden = !(s.on && s.phase === "flight");
    buildBtn.hidden = !(s.on && s.phase === "room" && s.build == null);
    live.hidden = !(s.on && (s.phase === "flight" || s.phase === "tally") && s.build == null);
    if (!s.on) {
      setPill("");
      showTally(false);
      buildBar.hidden = true;
    } else if (s.build) {
      setPill(
        s.build === "remove"
          ? "Tap a fan or a bouncer to take it away · drag to look along the range"
          : `Tap the ground to place a ${s.build === "fan" ? "fan" : "bouncer"} · drag to look along the range`
      );
    } else if (s.phase === "room") {
      setPill(
        performance.now() < s.voidUntil
          ? "Too short · pull back farther"
          : s.sling
            ? `${slingSpeed(s.sling).toFixed(0)} m/s · let go to launch`
            : "Press Boop, pull back, let go"
      );
    } else if (s.phase === "flight") {
      // The flight shows only the distance, the next wall and the puffs; a hint while the player learns
      const runs = Number(s.eco?.runs || 0);
      if (runs < 3) setPill(s.hold ? "Gliding · let go to dive" : "Hold to glide · let go to dive");
      else if (s.wallHint && runs < s.wallHint.until) setPill(s.wallHint.text);
      else setPill("");
    } else {
      setPill("");
    }
    refreshViewButton();
  }

  // ---- Wire -----------------------------------------------------------------
  const origHello = connection.onHello;
  connection.onHello = (hello) => {
    origHello?.(hello);
    view.configure(hello);
    s.walls = Array.isArray(hello?.range?.walls) ? hello.range.walls.slice() : [];
    s.openX = hello?.range?.open_x ?? scene.roomMax[0];
    view.setOn(s.on);
    if (hello?.range && !s.restored && (store.objects.length || Object.keys(store.best || {}).length)) {
      s.restored = true;
      send({ cmd: "range_restore", objects: store.objects, best: store.best });
    }
  };

  const origScene = connection.onScene;
  connection.onScene = (msg) => {
    origScene?.(msg);
    const r = msg?.range;
    if (!r) return;
    const wasOn = s.on;
    const prevPhase = s.phase;
    s.on = Boolean(r.on);
    s.phase = r.phase || "off";
    s.hold = Boolean(r.hold);
    s.objects = Array.isArray(r.objects) ? r.objects : [];
    s.best = r.best || {};
    if (r.levels) {
      s.levels = { ...s.levels, ...r.levels };
      renderLevels();
    }
    if (Number.isFinite(r.open_x)) s.openX = r.open_x;
    if (Number.isFinite(r.walls_broken)) s.wallsBroken = r.walls_broken;
    if (Number.isFinite(r.puffs_left)) s.puffsLeft = r.puffs_left;
    if (msg.economy?.range) {
      const wallsBefore = Number(s.eco?.walls_broken || 0);
      s.eco = msg.economy.range;
      s.money = Number(msg.economy.money_cents || 0);
      // A broken wall's new verb: its hint shows in the edge pill for the next 3 runs
      const wallsNow = Number(s.eco.walls_broken || 0);
      const w = wallsNow > wallsBefore && s.eco.runs > 0 ? s.eco.walls?.[wallsNow - 1] : null;
      if (w?.hint) s.wallHint = { text: w.hint, until: Number(s.eco.runs || 0) + 3 };
    }
    const ewalls = s.eco?.walls || [];
    const broken = Math.max(s.wallsBroken, Number(s.eco?.walls_broken || 0));
    view.setWalls(s.walls.map((w, i) => ({ best_n: Number(ewalls[i]?.best_n || 0), broken: i < broken })));
    if (!card.hidden) renderBuy();
    view.setObjects(s.objects);
    view.setBest(s.best.distance_m || 0);
    if (s.on !== wasOn) {
      view.setOn(s.on);
      if (s.on) {
        captureBase();
        s.view = "side";
        setOverride(true);
      } else {
        setBuild(null);
        setOverride(currentView() !== "room");
      }
    }
    if (r.last_run && r.last_run.id !== s.lastRunId) {
      s.lastRunId = r.last_run.id;
      s.lastRun = r.last_run;
      for (const cb of runEndListeners) {
        try {
          cb({
            id: r.last_run.id,
            end: r.last_run.end,
            measures: { ...r.last_run.measures },
            best: { ...s.best },
            records: (r.last_run.records || []).slice(),
          });
        } catch (err) {
          console.warn("range onRunEnd listener failed", err);
        }
      }
    }
    if (s.on && s.phase === "tally" && s.lastRun && s.tallyShownId !== s.lastRun.id && s.build == null) {
      s.tallyShownId = s.lastRun.id;
      showTally(true);
    } else if (s.on && s.phase === "tally" && !card.hidden && msg.economy?.range) {
      renderTally();
    }
    if (s.phase !== "tally") showTally(false);
    if (s.phase !== "flight" && prevPhase === "flight") s.gesture.reset();
    if (s.on && s.phase === "room" && prevPhase !== "room") {
      // Again (or the run did not start): one cut back to the room view
      side.reset(s.base?.viewW ?? 3, s.base?.viewH ?? 2);
      chase.reset();
      if (s.againAtMs > 0) {
        s.againMs.push(performance.now() - s.againAtMs);
        s.againAtMs = -1;
      }
    }
    if (s.phase === "flight" && prevPhase !== "flight") {
      s.gesture.reset();
      s.pointers.clear();
      s.liveMax = { h: 0, v: 0 };
      s.bestAtStart = s.best.distance_m || 0;
      s.passedBest = false;
    }
    saveStore();
    refreshUi();
  };

  const origEvent = state.onEvent;
  state.onEvent = (ev, snap) => {
    origEvent?.(ev, snap);
    if (ev.type === EVENT_TYPE.RANGE && ev.a === 1) s.liveMax = { h: 0, v: 0 };
    if (ev.type === EVENT_TYPE.RANGE && ev.a === 5 && Array.isArray(ev.vec)) {
      // A wall hit: the meter on the wall moves now; a break breaks the wall. No text.
      view.hitWall(Math.round(ev.vec[0]), Number(ev.vec[2]) || 0, ev.vec[1] > 0.5);
    }
    if (ev.type === EVENT_TYPE.RANGE && ev.a === 4) {
      // A run under 2 m: no card, Boop is back in the room
      s.voidUntil = performance.now() + 1800;
      refreshUi();
    }
  };

  // ---- Input ------------------------------------------------------------------
  function setHold(on) {
    if (on === s.hold) return;
    s.hold = on;
    send({ cmd: "range_hold", on });
    refreshUi();
  }

  /** The actions of the flight gesture (client/src/range_gesture.js): spread, tuck, puff. */
  function doGesture(actions) {
    for (const a of actions) {
      if (a === "spread") setHold(true);
      else if (a === "tuck") setHold(false);
      else if (a === "puff") send({ cmd: "range_puff" });
    }
  }

  function flightTouch() {
    return s.on && s.phase === "flight" && s.build == null;
  }

  // ---- The slingshot (the Range's launcher): press Boop, pull back, let go -------------
  /** How far up the Sling is (0 = the first band, 1 = the top band), from the band's full stretch. */
  function slingGrade() {
    const L = Number(s.levels.pull_length_m);
    const top = Number(s.levels.pull_length_max_m);
    if (!Number.isFinite(L) || !Number.isFinite(top) || top <= 0.5) return 0;
    return Math.max(0, Math.min(1, (L - 0.5) / (top - 0.5)));
  }
  /** The finger's pull (px) for a full stretch: a better Sling is a longer band, so Boop goes farther back. */
  function slingFull() {
    const base = Math.max(110, Math.min(300, 0.42 * Math.min(window.innerWidth, window.innerHeight)));
    return base * (0.55 + 0.45 * slingGrade());
  }
  function boopScreen() {
    const c = scene.projectToScreen(s.com[0], s.com[1], s.com[2]);
    const e = scene.projectToScreen(s.com[0] + 0.22, s.com[1], s.com[2]);
    return { x: c.x, y: c.y, r: Math.max(18, Math.hypot(e.x - c.x, e.y - c.y)) };
  }
  /** Pull (0..1) and launch angle (deg) from the finger: the launch goes opposite to the pull. */
  function slingAim(sl) {
    const dx = sl.x - sl.cx;
    const dy = sl.y - sl.cy;
    const pull = Math.min(1, Math.hypot(dx, dy) / slingFull());
    const ang = Math.max(5, Math.min(80, (Math.atan2(dy, -dx) * 180) / Math.PI));
    return { pull, ang };
  }
  function slingSpeed(sl) {
    return Number(s.levels.launch_speed_max_mps || 12) * slingAim(sl).pull;
  }
  function slingTouch() {
    return s.on && s.phase === "room" && s.build == null && s.hasCom;
  }

  function drawSling() {
    const W = window.innerWidth;
    const H = window.innerHeight;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (slingCanvas.width !== Math.round(W * dpr) || slingCanvas.height !== Math.round(H * dpr)) {
      slingCanvas.width = Math.round(W * dpr);
      slingCanvas.height = Math.round(H * dpr);
      slingCanvas.style.width = `${W}px`;
      slingCanvas.style.height = `${H}px`;
    }
    const g = slingCanvas.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    const sl = s.sling;
    slingCanvas.hidden = !sl;
    if (!sl) return;
    const { pull, ang } = slingAim(sl);
    const b = boopScreen();
    const a = (ang * Math.PI) / 180;
    const v = slingSpeed(sl);
    // The band: two strands from Boop's sides to the pouch under the finger. A better Sling is a
    // thicker, darker band, and it thins as it stretches.
    const grade = slingGrade();
    g.lineCap = "round";
    g.strokeStyle = grade > 0.5 ? "rgba(127,29,29,0.95)" : "rgba(124,45,18,0.92)";
    g.lineWidth = (6 + 5 * grade) * (1 - 0.45 * pull);
    for (const oy of [-b.r * 0.8, b.r * 0.8]) {
      g.beginPath();
      g.moveTo(b.x, b.y + oy);
      g.lineTo(sl.x, sl.y);
      g.stroke();
    }
    g.fillStyle = "#7c2d12";
    g.beginPath();
    g.arc(sl.x, sl.y, 9, 0, 2 * Math.PI);
    g.fill();
    // The arc without air (the real flight goes a little less far, or farther with a glide)
    const vx = v * Math.cos(a);
    const vy = v * Math.sin(a);
    const floorY = scene.roomMin[1];
    g.setLineDash([6, 8]);
    g.strokeStyle = "rgba(17,24,39,0.55)";
    g.lineWidth = 3;
    g.beginPath();
    let first = true;
    for (let i = 0; i <= 80; i++) {
      const t = i * 0.04;
      const y = s.com[1] + vy * t - 0.5 * 9.81 * t * t;
      if (y < floorY) break;
      const q = scene.projectToScreen(s.com[0] + vx * t, y, s.com[2]);
      if (first) g.moveTo(q.x, q.y);
      else g.lineTo(q.x, q.y);
      first = false;
      if (q.x > W + 40 || q.y < -40) break;
    }
    g.stroke();
    g.setLineDash([]);
    // The arrow: direction and force
    const ux = Math.cos(a);
    const uy = -Math.sin(a);
    const L = 30 + 90 * pull;
    const ax = b.x + ux * (b.r + 8);
    const ay = b.y + uy * (b.r + 8);
    const bx = ax + ux * L;
    const by = ay + uy * L;
    g.strokeStyle = "#1d4ed8";
    g.lineWidth = 6;
    g.beginPath();
    g.moveTo(ax, ay);
    g.lineTo(bx, by);
    g.stroke();
    g.fillStyle = "#1d4ed8";
    g.beginPath();
    g.moveTo(bx + ux * 14, by + uy * 14);
    g.lineTo(bx - uy * 9, by + ux * 9);
    g.lineTo(bx + uy * 9, by - ux * 9);
    g.closePath();
    g.fill();
    // The speed at the finger
    const label = `${v.toFixed(0)} m/s`;
    g.font = '800 22px system-ui, -apple-system, "Segoe UI", sans-serif';
    g.textAlign = "center";
    g.textBaseline = "bottom";
    g.lineWidth = 5;
    g.strokeStyle = "rgba(255,255,255,0.95)";
    g.strokeText(label, sl.x, sl.y - 16);
    g.fillStyle = "#111827";
    g.fillText(label, sl.x, sl.y - 16);
  }

  function endSling(ev, launch) {
    const sl = s.sling;
    s.sling = null;
    drawSling();
    if (!sl) return;
    const { pull, ang } = slingAim(sl);
    if (launch && pull >= 0.08) {
      const a = (ang * Math.PI) / 180;
      send({ cmd: "range_launch", dir: [Math.cos(a), Math.sin(a)], pull });
    }
    refreshUi();
  }

  let buildDrag = null;
  window.addEventListener(
    "pointerdown",
    (ev) => {
      if (ev.target !== canvas) return;
      if (slingTouch() && !s.sling) {
        const b = boopScreen();
        if (Math.hypot(ev.clientX - b.x, ev.clientY - b.y) <= Math.max(56, b.r * 1.7)) {
          ev.stopPropagation();
          ev.preventDefault();
          s.sling = { id: ev.pointerId, cx: b.x, cy: b.y, x: ev.clientX, y: ev.clientY };
          drawSling();
          refreshUi();
          return;
        }
      }
      if (flightTouch()) {
        ev.stopPropagation();
        ev.preventDefault();
        s.pointers.add(ev.pointerId);
        doGesture(s.gesture.press(ev.pointerId, performance.now(), puffMax() > 0));
      } else if (s.on && s.build) {
        ev.stopPropagation();
        ev.preventDefault();
        buildDrag = { id: ev.pointerId, x0: ev.clientX, y0: ev.clientY, pan0: s.buildPan, moved: false };
      }
    },
    { capture: true }
  );
  window.addEventListener(
    "pointermove",
    (ev) => {
      if (s.sling && ev.pointerId === s.sling.id) {
        ev.stopPropagation();
        ev.preventDefault();
        s.sling.x = ev.clientX;
        s.sling.y = ev.clientY;
        setPill(`${slingSpeed(s.sling).toFixed(0)} m/s · let go to launch`);
      } else if (buildDrag && ev.pointerId === buildDrag.id) {
        ev.stopPropagation();
        const dxPx = ev.clientX - buildDrag.x0;
        if (Math.abs(dxPx) > 8) buildDrag.moved = true;
        const mPerPx = (s.base?.viewW ?? 3) / Math.max(1, window.innerWidth);
        s.buildPan = Math.max(0, buildDrag.pan0 - dxPx * mPerPx);
      } else if (s.pointers.has(ev.pointerId)) {
        ev.stopPropagation();
      }
    },
    { capture: true }
  );
  const up = (ev) => {
    if (s.sling && ev.pointerId === s.sling.id) {
      ev.stopPropagation();
      endSling(ev, ev.type === "pointerup");
      return;
    }
    if (buildDrag && ev.pointerId === buildDrag.id) {
      ev.stopPropagation();
      const d = buildDrag;
      buildDrag = null;
      if (!d.moved && ev.type === "pointerup") buildTap(ev.clientX, ev.clientY);
      return;
    }
    if (s.pointers.has(ev.pointerId)) {
      ev.stopPropagation();
      s.pointers.delete(ev.pointerId);
      doGesture(s.gesture.release(ev.pointerId, performance.now(), puffMax() > 0 && ev.type === "pointerup"));
    }
  };
  window.addEventListener("pointerup", up, { capture: true });
  window.addEventListener("pointercancel", up, { capture: true });
  for (const name of ["touchstart", "touchmove", "touchend"]) {
    window.addEventListener(
      name,
      (ev) => {
        if (ev.target === canvas && (flightTouch() || (s.on && s.build) || s.sling)) ev.stopPropagation();
      },
      { capture: true, passive: true }
    );
  }
  window.addEventListener(
    "keydown",
    (ev) => {
      if (ev.code !== "Space" || ev.repeat || !flightTouch()) return;
      const t = ev.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "BUTTON")) return;
      ev.preventDefault();
      ev.stopPropagation();
      s.keyHold = true;
      doGesture(s.gesture.press("key", performance.now(), puffMax() > 0));
    },
    { capture: true }
  );
  window.addEventListener(
    "keyup",
    (ev) => {
      if (ev.code !== "Space" || !s.keyHold) return;
      s.keyHold = false;
      doGesture(s.gesture.release("key", performance.now(), puffMax() > 0));
    },
    { capture: true }
  );

  function buildTap(clientX, clientY) {
    const ray = scene.getRayFromClientPoint(clientX, clientY);
    const x = view.groundX(ray.origin, ray.dir);
    if (x == null) return;
    if (s.build === "remove") {
      const id = view.objectAt(x);
      if (id != null) send({ cmd: "range_remove", id });
      return;
    }
    if (x < s.openX + 1) {
      hud?.showToolHintText?.("Place it out on the range, past the open wall", 1800);
      return;
    }
    send({ cmd: "range_place", kind: s.build, x }).then((reply) => {
      if (reply && reply.ok === false && reply.error) hud?.showToolHintText?.(reply.error, 2000);
    });
  }

  modeBtn.addEventListener("click", () => {
    s.pointers.clear();
    send({ cmd: "range", on: !s.on });
  });
  endBtn.addEventListener("click", () => send({ cmd: "range_end" }));
  againBtn.addEventListener("click", () => {
    s.againAtMs = performance.now();
    showTally(false);
    send({ cmd: "range_again" });
  });
  buildBtn.addEventListener("click", () => setBuild("fan"));
  buyBtn.addEventListener("click", () => {
    if (buyBtn.dataset.key) send({ cmd: "buy", range: buyBtn.dataset.key });
  });
  bFan.addEventListener("click", () => setBuild("fan"));
  bBounce.addEventListener("click", () => setBuild("bouncer"));
  bRemove.addEventListener("click", () => setBuild("remove"));
  bDone.addEventListener("click", () => setBuild(null));
  viewBtn.addEventListener("click", () => {
    if (!experimentalAllowed()) return;
    if (s.on) s.view = nextView(s.view, true);
    else s.sandboxView = nextView(s.sandboxView, false);
    chase.reset();
    if (!s.on) setOverride(s.sandboxView !== "room");
    refreshUi();
  });
  chk1.addEventListener("change", () => {
    viewPrefs.experimental = chk1.checked;
    if (!chk1.checked) {
      s.view = "side";
      s.sandboxView = "room";
      if (!s.on) setOverride(false);
    }
    saveJson(VIEWS_KEY, viewPrefs);
    refreshUi();
  });
  chk2.addEventListener("change", () => {
    viewPrefs.eyesRaw = chk2.checked;
    saveJson(VIEWS_KEY, viewPrefs);
    chase.reset();
  });
  window.addEventListener("resize", () => {
    if (s.on) {
      // A resize is not play: new base, same offsets
      const keep = { active: side.active, t: side.t, zoom: side.zoom, zoomV: side.zoomV, u0: side.u0 };
      setOverride(false);
      captureBase();
      Object.assign(side, keep);
      setOverride(true);
    }
    refreshUi();
  });

  // ---- Per frame -------------------------------------------------------------
  const _q = new THREE.Vector3();
  function trackCom(dt) {
    const c = scene._comPos;
    const x = c[0];
    const y = c[1];
    const z = c[2];
    if (!s.hasCom || !(dt > 0)) {
      s.com = [x, y, z];
      s.vel = [0, 0, 0];
      s.hasCom = true;
      return;
    }
    const vx = (x - s.com[0]) / dt;
    const vy = (y - s.com[1]) / dt;
    const vz = (z - s.com[2]) / dt;
    if (Math.hypot(vx, vy, vz) > 150) {
      // a teleport (Again, reset): no speed
      s.vel = [0, 0, 0];
    } else {
      const a = 1 - Math.exp(-dt / 0.06);
      s.vel[0] += (vx - s.vel[0]) * a;
      s.vel[1] += (vy - s.vel[1]) * a;
      s.vel[2] += (vz - s.vel[2]) * a;
    }
    s.com = [x, y, z];
  }

  function headForward() {
    const f = scene.getHeadForward?.(0);
    if (!f) return null;
    return Array.isArray(f) ? f : [f.x, f.y, f.z];
  }

  let guideShown = null;
  function update(nowMs) {
    const g = document.getElementById("first-play-guide");
    const gs = Boolean(g && !g.classList.contains("hidden"));
    if (gs !== guideShown) {
      guideShown = gs;
      layout();
    }
    const dt = s.lastMs > 0 ? Math.min(0.1, (nowMs - s.lastMs) / 1000) : 1 / 60;
    s.lastMs = nowMs;
    trackCom(dt);

    // Reduced Motion locks the experimental views
    const v = currentView();
    if (!s.on) {
      if (s.overrideOn && v === "room") setOverride(false);
      if (!s.overrideOn && v !== "room") setOverride(true);
    }
    if (reducedMotion() && !viewBtn.hidden) refreshViewButton();

    if (s.on) {
      const b = s.base;
      if (!b) captureBase();
      const base = s.base;
      if (s.build) {
        // Build: the camera looks where the player drags it (user motion only)
        s.cam.pos = [base.pos[0] + s.buildPan, base.pos[1], base.pos[2]];
        s.cam.target = [base.target[0] + s.buildPan, base.target[1], base.target[2]];
        s.cam.up = [0, 1, 0];
      } else if (v === "side") {
        const floorY = scene.roomMin[1];
        const off = side.update(dt, {
          dx: s.com[0] - base.cx,
          h: s.com[1] - floorY,
          floorV: 0.5 + (floorY - base.cy) / base.viewH,
          floorOffset: base.cy - floorY,
          run: s.phase === "flight" || s.phase === "tally",
        });
        // Dolly about the room view's centre on the plane of Boop (z = 0), then slide
        const z = off.zoom;
        const C = [base.cx, base.cy, 0];
        const pos = [0, 1, 2].map((i) => C[i] + (base.pos[i] - C[i]) * z);
        pos[0] += off.x;
        pos[1] += off.y;
        s.cam.pos = pos;
        s.cam.target = [0, 1, 2].map((i) => pos[i] + (base.target[i] - base.pos[i]));
        s.cam.up = [0, 1, 0];
      }
      view.update(s.cam.pos[0], s.com, v === "side" && !s.build ? side.state.zoom : 1);
      if (s.sling) drawSling();
      // Live numbers
      const floorY = scene.roomMin[1];
      const dist = Math.max(0, s.com[0] - s.openX);
      const speed = Math.hypot(s.vel[0], s.vel[1], s.vel[2]);
      const h = Math.max(0, s.com[1] - floorY);
      if (s.phase === "flight") {
        s.liveMax.h = Math.max(s.liveMax.h, h);
        s.liveMax.v = Math.max(s.liveMax.v, speed);
        liveDist.textContent = `${dist.toFixed(1)} m`;
        if (!s.passedBest && s.bestAtStart >= 2 && dist > s.bestAtStart) {
          // Past the best line: the line itself pulses. No words over the play (the card says it).
          s.passedBest = true;
          view.pulseBest();
        }
        // In flight: the distance, the next wall and the puffs, at fixed places. Nothing else.
        const nw = nextWall();
        liveSub.textContent = nw ? `${nw.name}: ${nw.at_m} m, ${(nw.need_n / 1000).toFixed(1)} kN` : "All walls are down";
        const pm = puffMax();
        const left = Math.max(0, Math.min(pm, s.puffsLeft));
        livePuffs.textContent = pm > 0 ? "●".repeat(left) + "○".repeat(pm - left) : "";
        doGesture(s.gesture.tick(performance.now()));
      } else if (s.phase === "tally" && s.lastRun) {
        liveDist.textContent = `${formatMeasure("distance_m", s.lastRun.measures?.distance_m)}`;
        liveSub.textContent = "Run over";
        livePuffs.textContent = "";
        renderTotal(performance.now());
      }
    }
    if (s.overrideOn && v !== "side" && v !== "room" && !s.build) {
      const mode = v === "eyes" && viewPrefs.eyesRaw ? "eyes_raw" : v;
      const fwd = headForward();
      const head = scene._headPos ? [scene._headPos[0], scene._headPos[1], scene._headPos[2]] : s.com;
      const out = chase.update(dt, mode, { com: s.com, vel: s.vel, head, headFwd: fwd, headUp: null });
      s.cam.pos = out.pos.slice();
      s.cam.target = [out.pos[0] + out.dir[0], out.pos[1] + out.dir[1], out.pos[2] + out.dir[2]];
      s.cam.up = out.up.slice();
    }
    if (s.overrideOn) {
      scene._applyCamera();
    }

    // Off-screen pointer (side view)
    if (s.on && v === "side" && !s.build && s.phase !== "room") {
      const p = scene.projectToScreen(s.com[0], s.com[1], s.com[2]);
      const w = window.innerWidth;
      if (p.x > w - 8 || p.x < 8) {
        const ahead = p.x > w - 8;
        const camCx = s.cam.target[0];
        const gap = Math.abs(s.com[0] - camCx);
        ptr.textContent = ahead ? `Boop ${gap.toFixed(0)} m ›` : `‹ Boop ${gap.toFixed(0)} m`;
        ptr.style.top = `${Math.round(Math.min(window.innerHeight - 60, Math.max(80, p.y)))}px`;
        ptr.style.left = ahead ? "" : "8px";
        ptr.style.right = ahead ? "8px" : "";
        ptr.hidden = false;
      } else {
        ptr.hidden = true;
      }
    } else {
      ptr.hidden = true;
    }

    if (s.sampling && s.samples.length < SAMPLE_CAP) sample(nowMs);
  }

  function sample(nowMs) {
    const cam = scene.camera;
    cam.updateMatrixWorld();
    const e = cam.matrixWorld.elements;
    // camera axes: right = col 0, up = col 1, back = col 2
    const right = [e[0], e[1], e[2]];
    const upv = [e[4], e[5], e[6]];
    const fwd = [-e[8], -e[9], -e[10]];
    const roll = Math.atan2(right[1], upv[1]);
    const pitch = Math.asin(Math.max(-1, Math.min(1, fwd[1])));
    const yaw = Math.atan2(fwd[0], -fwd[2]);
    _q.set(s.com[0], s.com[1], s.com[2]).project(cam);
    s.samples.push({
      t: nowMs / 1000,
      x: cam.position.x,
      y: cam.position.y,
      z: cam.position.z,
      fov: cam.fov,
      roll,
      pitch,
      yaw,
      fwd,
      boopX: (_q.x + 1) / 2,
      boopY: (1 - _q.y) / 2,
      phase: s.phase,
      view: currentView(),
      build: Boolean(s.build),
      on: s.on,
      side: s.on && currentView() === "side" && !s.build ? side.state : null,
    });
  }

  refreshUi();
  requestAnimationFrame(() => refreshUi());

  // ---- Hooks ----------------------------------------------------------------
  const api = {
    /** The end-of-run record: {id, end, measures: {name: value}, best, records}. Returns an unsubscribe. */
    onRunEnd(cb) {
      runEndListeners.add(cb);
      return () => runEndListeners.delete(cb);
    },
    getState() {
      return {
        on: s.on,
        phase: s.phase,
        hold: s.hold,
        view: currentView(),
        experimental: viewPrefs.experimental,
        experimentalAllowed: experimentalAllowed(),
        eyesRaw: viewPrefs.eyesRaw,
        reducedMotion: reducedMotion(),
        build: s.build,
        objects: s.objects.slice(),
        best: { ...s.best },
        lastRun: s.lastRun ? JSON.parse(JSON.stringify(s.lastRun)) : null,
        tallyVisible: !card.hidden,
        overrideOn: s.overrideOn,
        com: s.com.slice(),
        vel: s.vel.slice(),
        base: s.base ? JSON.parse(JSON.stringify(s.base)) : null,
        side: side.state,
        againMs: s.againMs.slice(),
        pill: pill.hidden ? "" : pill.textContent,
        levels: { ...s.levels },
        eco: s.eco ? JSON.parse(JSON.stringify(s.eco)) : null,
        money: s.money,
        wallsBroken: s.wallsBroken,
        puffsLeft: s.puffsLeft,
        liveSub: liveSub.textContent,
        cardTotal: paySum.textContent,
        sling: Boolean(s.sling),
        passedBest: s.passedBest,
      };
    },
    startSampling() {
      s.samples = [];
      s.sampling = true;
    },
    stopSampling() {
      s.sampling = false;
      const out = s.samples;
      s.samples = [];
      return out;
    },
    setExperimental(on, eyesRaw = false) {
      chk1.checked = Boolean(on);
      chk1.dispatchEvent(new Event("change"));
      chk2.checked = Boolean(eyesRaw);
      chk2.dispatchEvent(new Event("change"));
    },
    cycleView() {
      viewBtn.click();
      return currentView();
    },
    /** Test hook: the kit by level, {sling, skin, bounce, puff_count, puff_power} (and walls, fill). */
    setLevels(levels) {
      return send({ cmd: "range_levels", ...levels });
    },
    update,
  };
  window.__squishyRange = api;
  return api;
}
