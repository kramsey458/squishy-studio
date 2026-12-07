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
.rg-card{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:20;pointer-events:auto;
width:min(360px,calc(100vw - 32px));padding:16px;border-radius:16px;background:rgba(255,255,255,0.97);color:#111827;
box-shadow:0 12px 40px rgba(17,24,39,0.25);font:500 14px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif}
.rg-card h2{margin:0 0 4px;font:700 14px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;color:#6b7280}
.rg-hero{text-align:center;margin:0 0 10px}
.rg-hero .n{font:800 56px/1 system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums;letter-spacing:-1px}
.rg-hero .u{font:800 24px/1 system-ui,-apple-system,"Segoe UI",sans-serif;margin-left:4px}
.rg-hero .b{margin-top:4px;font:700 14px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;color:#6b7280}
.rg-hero .b.new{color:#15803d}
.rg-pay:empty{display:none}
.rg-pay{text-align:center;margin:0 0 10px;font:800 18px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif}
.rg-rows{display:grid;grid-template-columns:1fr auto auto;gap:4px 12px;align-items:baseline;margin-bottom:14px;font-size:13px}
.rg-rows .v{font-weight:800;font-variant-numeric:tabular-nums;text-align:right}
.rg-rows .b{color:#6b7280;font-size:12px;text-align:right;font-variant-numeric:tabular-nums}
.rg-rows .new{color:#15803d;font-weight:800}
.rg-actions{display:flex;gap:10px}
.rg-actions .rg-btn{flex:1}
.rg-actions .rg-btn.primary{flex:2;font-size:16px}
.rg-build{position:fixed;left:0;right:0;margin:0 auto;width:max-content;max-width:calc(100vw - 24px);box-sizing:border-box;z-index:15;display:flex;gap:8px;flex-wrap:wrap;justify-content:center;
pointer-events:auto;padding:8px;border-radius:999px;background:rgba(255,255,255,0.9);box-shadow:0 4px 14px rgba(24,34,52,0.14)}
.rg-build[hidden]{display:none}
.rg-ptr{position:fixed;z-index:13;pointer-events:none;padding:6px 10px;border-radius:999px;background:rgba(255,255,255,0.94);
color:#182234;font:700 13px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;box-shadow:0 2px 8px rgba(24,34,52,0.16)}
.rg-sling{position:fixed;left:0;top:0;width:100vw;height:100vh;z-index:12;pointer-events:none}
.rg-live.pop .rg-dist{animation:rgpop .55s ease-out;color:#b45309}
@keyframes rgpop{0%{transform:scale(1)}35%{transform:scale(1.28)}100%{transform:scale(1)}}
.rg-next{text-align:center;margin:-4px 0 10px;font:700 14px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;color:#374151}
.rg-lv{display:flex;align-items:center;gap:8px;margin:6px 0}
.rg-lv .t{flex:1;font-size:13px}
.rg-lv .u{display:block;color:#6b7280;font-size:11px}
.rg-lv button{min-width:34px;min-height:34px;border-radius:10px;border:1px solid #d1d5db;background:#fff;font:800 16px/1 system-ui,sans-serif}
.rg-lv .n{min-width:22px;text-align:center;font-weight:800;font-variant-numeric:tabular-nums}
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
    levels: { launch_power_level: 1, glide_level: 1, bounce_level: 1, level_max: 10, launch_speed_max_mps: 12 },
    sling: null, // {id, x, y}: a pull in progress (screen px)
    voidUntil: 0,
    bestAtStart: 0,
    passedBest: false,
    popUntil: 0,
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
  live.append(liveDist, liveSub);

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
  const cardTitle = el("h2", "", "Run");
  const hero = el("div", "rg-hero");
  // The economy fills this (the pay of the run) from window.__squishyRange.onRunEnd; empty, it takes no room
  const pay = el("div", "rg-pay");
  pay.dataset.rangePay = "";
  const rows = el("div", "rg-rows");
  const actions = el("div", "rg-actions");
  const againBtn = el("button", "rg-btn primary", "Again");
  againBtn.type = "button";
  againBtn.id = "btn-range-again";
  const cardBuildBtn = el("button", "rg-btn", "Build");
  cardBuildBtn.type = "button";
  cardBuildBtn.id = "btn-range-card-build";
  actions.append(cardBuildBtn, againBtn);
  const nextLine = el("div", "rg-next", "");
  card.append(cardTitle, hero, nextLine, pay, rows, actions);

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

  // Settings group "Range upgrades (test)": sets the three levels until the economy sets them
  const lvGroup = el("div", "setting-group");
  lvGroup.id = "settings-range-upgrades";
  const lvHead = el("div", "setting-label-row");
  lvHead.appendChild(el("span", "setting-label", "Range upgrades (test)"));
  lvGroup.appendChild(lvHead);
  const lvRows = {};
  for (const [key, name] of [
    ["launch_power_level", "Launch band"],
    ["glide_level", "Glide skin"],
    ["bounce_level", "Springy lane"],
  ]) {
    const row = el("div", "rg-lv");
    const t = el("span", "t", name);
    const u = el("span", "u", "");
    t.appendChild(u);
    const minus = el("button", "", "−");
    minus.type = "button";
    minus.id = `rg-lv-${key}-down`;
    const n = el("span", "n", "1");
    const plus = el("button", "", "+");
    plus.type = "button";
    plus.id = `rg-lv-${key}-up`;
    minus.addEventListener("click", () => send({ cmd: "range_levels", [key]: (s.levels[key] || 1) - 1 }));
    plus.addEventListener("click", () => send({ cmd: "range_levels", [key]: (s.levels[key] || 1) + 1 }));
    row.append(t, minus, n, plus);
    lvGroup.appendChild(row);
    lvRows[key] = { n, u };
  }
  if (settingsPanel) settingsPanel.appendChild(lvGroup);

  function renderLevels() {
    const L = s.levels;
    const set = (k, unit) => {
      if (!lvRows[k]) return;
      lvRows[k].n.textContent = String(L[k] ?? 1);
      lvRows[k].u.textContent = unit;
    };
    const kn = Number.isFinite(L.band_force_n) ? `${(L.band_force_n / 1000).toFixed(1)} kN band · ` : "";
    set("launch_power_level", `${kn}${Number(L.launch_speed_max_mps || 12).toFixed(0)} m/s at full pull`);
    set("glide_level", `${Number(L.glide_area_m2 || 0.18).toFixed(2)} m² skin · lift ${Number(L.glide_lift_to_drag || 5).toFixed(1)}× its drag`);
    set("bounce_level", `gives back ${Math.round(100 * (L.lane_spring_share || 0))} % of a hit's lost speed`);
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

  function renderTally() {
    const run = s.lastRun;
    if (!run) return;
    cardTitle.textContent = run.end === "tap" ? `Run ${run.id} (ended)` : `Run ${run.id}`;
    rows.textContent = "";
    const newBest = new Set(run.records || []);
    // Distance first and big
    hero.textContent = "";
    const d = run.measures?.distance_m;
    const n = el("span", "n", Number.isFinite(d) ? d.toFixed(1) : "-");
    const u = el("span", "u", "m");
    const hb = el(
      "div",
      newBest.has("distance_m") ? "b new" : "b",
      newBest.has("distance_m") ? "New best distance!" : `best ${formatMeasure("distance_m", s.best?.distance_m)}`
    );
    hero.append(n, u, hb);
    const signs = (view.signs || []).filter((m) => Number.isFinite(m)).sort((a, b) => a - b);
    const next = Number.isFinite(d) ? signs.find((m) => m > d) : null;
    nextLine.textContent = next != null ? `${(next - d).toFixed(1)} m to the ${next} m sign` : "Past the last sign!";
    for (const name of Object.keys(MEASURE_LABELS)) {
      if (name === "distance_m") continue;
      const v = run.measures?.[name];
      const lab = el("span", "", MEASURE_LABELS[name][0]);
      const val = el("span", "v", formatMeasure(name, v));
      const best = el("span", newBest.has(name) ? "b new" : "b", newBest.has(name) ? "New best!" : `best ${formatMeasure(name, s.best?.[name])}`);
      lab.dataset.measure = name;
      rows.append(lab, val, best);
    }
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
      setPill(s.hold ? "Gliding · let go to dive" : "Hold to glide · let go to dive");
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
    }
    if (s.phase !== "tally") showTally(false);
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

  function flightTouch() {
    return s.on && s.phase === "flight" && s.build == null;
  }

  // ---- The slingshot (the Range's launcher): press Boop, pull back, let go -------------
  function slingFull() {
    return Math.max(90, Math.min(240, 0.3 * Math.min(window.innerWidth, window.innerHeight)));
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
    // The band: two strands from Boop's sides to the pouch under the finger
    g.lineCap = "round";
    g.strokeStyle = "rgba(124,45,18,0.92)";
    g.lineWidth = 7 - 3 * pull;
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
        setHold(true);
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
      if (s.pointers.size === 0 && !s.keyHold) setHold(false);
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
      setHold(true);
    },
    { capture: true }
  );
  window.addEventListener(
    "keyup",
    (ev) => {
      if (ev.code !== "Space" || !s.keyHold) return;
      s.keyHold = false;
      if (s.pointers.size === 0) setHold(false);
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
  cardBuildBtn.addEventListener("click", () => setBuild("fan"));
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
          // Past the best line: a small pop of the number (no camera motion)
          s.passedBest = true;
          s.popUntil = performance.now() + 1500;
          live.classList.remove("pop");
          void live.offsetWidth;
          live.classList.add("pop");
        }
        liveSub.textContent =
          performance.now() < s.popUntil ? "New best!" : `${speed.toFixed(1)} m/s · ${h.toFixed(1)} m up`;
      } else if (s.phase === "tally" && s.lastRun) {
        liveDist.textContent = `${formatMeasure("distance_m", s.lastRun.measures?.distance_m)}`;
        liveSub.textContent = "Run over";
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
    /** The economy sets the upgrade levels: {launch_power_level, glide_level, bounce_level} (1 to 10). */
    setLevels(levels) {
      return send({ cmd: "range_levels", ...levels });
    },
    update,
  };
  window.__squishyRange = api;
  return api;
}
