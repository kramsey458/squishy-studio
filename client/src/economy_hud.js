// The force economy and its progress ramp on screen (docs/GAME.md §10).
// Mounted from main.js with one call.
//
// It adds, from this module only:
// - the ramp strip, top left under the top bar, always on screen: the next
//   thing to buy and the one after it with bars to their price, a goal with
//   its progress, and the rank with its bar. Tap "Next" to buy (two taps).
//   A short line under it says what happened (goal done, new star, rank up)
//   and what a locked tool needs: one place, no second copy, never cut off;
// - a money card above the tool bar: money and the Shop button;
// - the panel (Shop, Goals, Record book, Ways, Save) at the side, away from
//   Boop, with a sign when its list goes on below;
// - a pop at the impact point of each reward, in plain words: "+$1.20 Hard
//   hit". It grows with the size of the hit, and a short tone rises with it;
// - a price on each locked tool button, and buy on a second tap.
//
// The view never moves: no camera shake, zoom or tilt, and no full-screen
// flash. The pops are small and local, and they do not rise when the player
// asks for reduced motion.

import { getToolHint, getToolLabel } from "./controls_logic.js";
import {
  EconomyModel,
  SavePolicy,
  exportSaveText,
  formatMoney,
  formatPrice,
  itemName,
  parseSaveText,
  popText,
} from "./economy.js";
import { EVENT_TYPE } from "./protocol.js";
import { createIconSvg } from "./tool_icons.js";

const POP_POOL = 10;
const POP_MS = 1100;
const STAR_JOIN_MS = 700; // stars this close together share one pop
const CONFIRM_MS = 3000;
const MSG_MS = 6000;
const CHEER_MS = 2600;

const CSS = `
.econ-card{position:relative;display:inline-flex;flex-wrap:nowrap;align-items:center;justify-content:center;gap:4px 8px;
  flex-shrink:0;max-width:44vw;padding:3px 8px;border-radius:10px;background:rgba(255,255,255,0.9);
  backdrop-filter:blur(10px);border:1px solid rgba(24,34,52,0.12);box-shadow:0 4px 14px rgba(24,34,52,0.08);
  font-size:12px;color:#182234;pointer-events:auto;white-space:nowrap}
.econ-card[hidden]{display:none}
.econ-money{font-weight:800;font-size:14px;font-variant-numeric:tabular-nums;color:#0f766e;text-align:right}
.econ-money.econ-up{color:#059669}
.econ-next{display:none}
.econ-best{display:none}
.econ-more{display:inline-flex;align-items:center;gap:5px;min-height:28px;border:1px solid rgba(24,34,52,0.16);background:#fff;border-radius:999px;padding:3px 9px;font:inherit;font-weight:700;cursor:pointer;color:#0f172a;white-space:nowrap}
.econ-more.econ-can{background:rgba(16,185,129,0.16);border-color:#10b981;color:#065f46}
.econ-more[aria-expanded="true"]{background:#0f766e;color:#fff;border-color:#0f766e}
@media (pointer:coarse),(max-width:900px){.econ-more{min-height:44px;min-width:44px;padding-left:10px;padding-right:10px}.econ-card{padding:2px 4px;gap:4px;max-width:none}}
@media (max-width:560px){.econ-card{padding:2px 4px;gap:4px;font-size:11.5px}.econ-money{font-size:12.5px}}

.ramp-strip{position:fixed;left:calc(8px + env(safe-area-inset-left,0px));top:64px;z-index:17;display:flex;flex-direction:column;gap:3px;
  width:min(300px,calc(58vw - 8px));pointer-events:none;font-size:12px;color:#182234;text-align:left}
.ramp-strip[hidden]{display:none}
.ramp-step{pointer-events:auto;display:grid;grid-template-columns:1fr auto;align-items:center;column-gap:6px;row-gap:2px;
  width:100%;box-sizing:border-box;padding:4px 8px;border-radius:10px;border:1px solid rgba(24,34,52,0.12);
  background:rgba(255,255,255,0.9);backdrop-filter:blur(8px);font:inherit;color:inherit;text-align:left;cursor:pointer;line-height:1.2}
.ramp-step[hidden]{display:none}
.ramp-step .ramp-what{font-weight:700;min-width:0;overflow-wrap:anywhere}
.ramp-step .ramp-what small{display:block;font-weight:600;font-size:10.5px;color:#475569}
.ramp-step .ramp-side{font-weight:800;font-variant-numeric:tabular-nums;white-space:nowrap}
.ramp-bar{grid-column:1 / -1;height:5px;border-radius:3px;background:rgba(24,34,52,0.12);overflow:hidden}
.ramp-bar i{display:block;height:100%;width:0;border-radius:3px;background:#0f766e;transition:width 240ms ease-out}
.ramp-step.ramp-can{border-color:#10b981;background:rgba(236,253,245,0.95)}
.ramp-step.ramp-can .ramp-side{color:#047857}
.ramp-step.ramp-confirm{border-color:#059669;box-shadow:0 0 0 2px rgba(5,150,105,0.35)}
.ramp-step[data-kind="then"]{padding:2px 8px;font-size:11px;background:rgba(255,255,255,0.78)}
.ramp-step[data-kind="then"] .ramp-bar{height:3px}
.ramp-step[data-kind="goal"] .ramp-bar i{background:#7c3aed}
.ramp-step[data-kind="rank"] .ramp-bar i{background:#d97706}
.ramp-step[data-kind="sandbox"]{cursor:default;background:rgba(255,251,235,0.95);border-color:#f59e0b}
.ramp-step button{pointer-events:auto;min-height:28px;border:1px solid rgba(24,34,52,0.2);background:#fff;border-radius:8px;padding:3px 10px;font:inherit;font-weight:800;cursor:pointer;color:#0f172a}
.ramp-line{pointer-events:auto;display:flex;align-items:flex-start;gap:6px;padding:5px 8px;border-radius:10px;font-weight:700;line-height:1.25;
  background:rgba(15,23,42,0.9);color:#fff;white-space:normal;overflow-wrap:anywhere}
.ramp-line[hidden]{display:none}
.ramp-line span{flex:1 1 auto}
.ramp-line button{appearance:none;border:0;background:transparent;color:#fff;font-size:18px;line-height:1;min-width:28px;min-height:28px;border-radius:6px;cursor:pointer}
.ramp-cheer{background:rgba(124,58,237,0.94)}
.ramp-cheer.ramp-rank{background:rgba(180,83,9,0.95)}
.ramp-cheer.ramp-in{animation:ramp-in 260ms ease-out}
@keyframes ramp-in{from{transform:scale(0.92);opacity:0.4}to{transform:scale(1);opacity:1}}
@media (prefers-reduced-motion: reduce){.ramp-cheer.ramp-in{animation:none}.ramp-bar i{transition:none}}
@media (pointer:coarse){button.ramp-step,.ramp-step[data-kind="sandbox"],.ramp-step button{min-height:44px}.ramp-line button{min-width:44px;min-height:44px}}
@media (max-height:460px){.ramp-strip{width:min(280px,36vw);font-size:11px;gap:2px}.ramp-step{padding:2px 7px}.ramp-step .ramp-what small{display:none}}

.econ-panel{position:fixed;left:calc(8px + env(safe-area-inset-left,0px));top:64px;bottom:96px;width:min(360px,calc(42vw));
  display:flex;flex-direction:column;background:#fff;color:#182234;border-radius:12px;padding:8px 10px 6px;
  border:1px solid rgba(24,34,52,0.12);box-shadow:0 8px 24px rgba(15,23,42,0.18);font-size:12.5px;text-align:left;z-index:45;white-space:normal;pointer-events:auto}
.econ-panel[hidden]{display:none}
@media (max-width:700px) and (orientation:portrait){.econ-panel{width:calc(100vw - 16px);bottom:auto;max-height:40vh}}
.econ-panel-head{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:6px;flex:0 0 auto}
.econ-tabs{display:flex;flex-wrap:wrap;gap:4px;flex:1 1 auto}
.econ-tabs button{min-height:26px;border:1px solid rgba(24,34,52,0.12);background:#f1f5f9;border-radius:999px;padding:3px 9px;font:inherit;font-size:11.5px;cursor:pointer;color:#182234;white-space:nowrap}
.econ-tabs button[aria-selected="true"]{background:#0f766e;color:#fff;border-color:#0f766e}
.econ-close{appearance:none;border:1px solid rgba(24,34,52,0.15);background:#fff;color:#334155;font:inherit;font-weight:700;min-width:36px;min-height:32px;border-radius:8px;cursor:pointer;flex-shrink:0;padding:0 8px}
.econ-close:hover{background:rgba(24,34,52,0.08);color:#0f172a}
.econ-scroll{flex:1 1 auto;min-height:0;overflow:auto;overscroll-behavior:contain}
.econ-more-sign{flex:0 0 auto;text-align:center;font-size:11px;font-weight:700;color:#0f766e;padding:3px 0 0;border-top:1px solid rgba(24,34,52,0.08)}
.econ-more-sign[hidden]{display:none}
.econ-sec{font-size:11px;font-weight:800;color:#475569;text-transform:uppercase;letter-spacing:0.04em;margin:8px 0 2px}
.econ-list{list-style:none;margin:0;padding:0}
.econ-list li{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:5px 0;border-bottom:1px solid rgba(24,34,52,0.06)}
.econ-list li > span:first-child{min-width:0;flex:1 1 auto}
.econ-list li.econ-done{color:#065f46}
.econ-list li.econ-todo{color:#334155}
.econ-hint{color:#64748b;font-size:11.5px}
.econ-badge{flex-shrink:0;font-weight:800;font-size:11.5px;border-radius:7px;padding:2px 7px;white-space:nowrap}
.econ-badge.econ-owned{background:rgba(16,185,129,0.15);color:#065f46}
.econ-badge.econ-locked{background:rgba(100,116,139,0.14);color:#334155}
.econ-badge.econ-later{background:rgba(245,158,11,0.15);color:#92400e}
.econ-list li button.econ-buy{flex-shrink:0;border:1px solid #10b981;background:rgba(16,185,129,0.14);color:#065f46;font:inherit;font-weight:800;border-radius:8px;padding:3px 10px;cursor:pointer}
.econ-list li button.econ-buy.econ-confirm{background:#059669;color:#fff}
.econ-mini{display:block;height:3px;margin-top:3px;border-radius:2px;background:rgba(24,34,52,0.1);overflow:hidden;max-width:140px}
.econ-mini i{display:block;height:100%;background:#0f766e}
.econ-stars{color:#d97706;letter-spacing:1px;white-space:nowrap}
.econ-panel textarea{width:100%;min-height:64px;font:11px Consolas,monospace;margin:4px 0;box-sizing:border-box}
.econ-panel .econ-row{display:flex;gap:6px;flex-wrap:wrap;margin:4px 0}
.econ-panel .econ-row button{border:1px solid rgba(24,34,52,0.15);background:#fff;border-radius:6px;padding:3px 9px;font:inherit;cursor:pointer}
@media (pointer:coarse){.econ-tabs button,.econ-close,.econ-panel .econ-row button,.econ-list li button.econ-buy{min-height:44px;min-width:44px}}
.econ-price{margin-left:4px;font-size:10px;font-weight:800;color:#047857;background:rgba(16,185,129,0.14);border-radius:5px;padding:0 4px}
.tool-btn.econ-next-tool{outline:2px solid rgba(16,185,129,0.55);outline-offset:1px}
.tool-btn.econ-confirm{outline:2px solid #059669}
.econ-pops{position:fixed;inset:0;pointer-events:none;z-index:30;overflow:hidden}
.econ-pop{position:fixed;left:0;top:0;transform:translate(-50%,-100%);white-space:nowrap;font-weight:800;font-size:13px;
  color:#0f172a;background:rgba(255,255,255,0.92);border:1px solid rgba(15,118,110,0.35);border-radius:999px;padding:1px 8px;
  opacity:0;font-variant-numeric:tabular-nums}
.econ-pop b{font-weight:800;margin-left:5px}
.econ-pop small{font-weight:700;font-size:10.5px;color:#475569;margin-left:5px}
.econ-pop[data-size="2"]{font-size:14px}
.econ-pop[data-size="3"]{font-size:15px;border-color:#0f766e}
.econ-pop[data-size="4"]{font-size:16.5px;border-color:#0f766e;color:#065f46}
.econ-pop[data-size="5"]{font-size:18px;border-color:#7c3aed;color:#5b21b6}
.econ-pop[data-size="6"]{font-size:19.5px;border-color:#d97706;color:#92400e}
.econ-pop[data-size="7"]{font-size:21px;border-color:#dc2626;color:#991b1b}
`;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function prefersReducedMotion(scene) {
  if (scene?.feelSettings?.reducedMotion) return true;
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

function bar(frac, cls = "ramp-bar") {
  const b = el("span", cls);
  const i = el("i");
  i.style.width = `${Math.round(Math.max(0, Math.min(1, frac)) * 100)}%`;
  b.appendChild(i);
  return b;
}

function stars(n, of) {
  const k = Math.max(0, Number(n) || 0);
  if (of === null || of === undefined) return k ? `★ ${k}` : "☆";
  return "★".repeat(Math.min(k, of)) + "☆".repeat(Math.max(0, of - k));
}

/**
 * Mount the economy HUD. Call once, after main.js set its connection
 * callbacks and `state.onEvent`: this chains them.
 * @param {{connection:any, state:any, scene:any, hud:any, storage?:Storage, audio?:any}} deps
 */
export function mountEconomyHud({ connection, state, scene, hud, storage, audio }) {
  const model = new EconomyModel();
  const policy = new SavePolicy(storage ?? safeLocalStorage());
  const listeners = new Set();
  const mySeqs = new Map(); // seq -> what it was for
  let restoreSeq = -1;

  // -- DOM ------------------------------------------------------------
  const style = el("style");
  style.textContent = CSS;
  document.head.appendChild(style);

  const card = el("div", "econ-card");
  card.hidden = true;
  card.setAttribute("aria-label", "Money");
  const money = el("span", "econ-money", "$0.00");
  money.title = "Your money. Hit Boop to earn more.";
  const nextBtn = el("button", "econ-next", ""); // kept for view_framing.js, the strip shows the next step
  nextBtn.type = "button";
  nextBtn.hidden = true;
  const moreBtn = el("button", "econ-more", "Shop");
  moreBtn.type = "button";
  moreBtn.setAttribute("aria-expanded", "false");
  card.append(money, nextBtn, moreBtn);

  const toolBar = document.getElementById("tool-bar");
  const hudRoot = document.getElementById("hud-root") || document.body;
  const dock = toolBar?.parentElement || hudRoot;
  if (toolBar) dock.insertBefore(card, toolBar);
  else dock.appendChild(card);

  const strip = el("div", "ramp-strip");
  strip.hidden = true;
  strip.setAttribute("aria-label", "What is next");
  const stepNext = el("button", "ramp-step ramp-next");
  stepNext.type = "button";
  stepNext.dataset.kind = "next";
  const stepThen = el("button", "ramp-step");
  stepThen.type = "button";
  stepThen.dataset.kind = "then";
  const stepGoal = el("button", "ramp-step");
  stepGoal.type = "button";
  stepGoal.dataset.kind = "goal";
  const stepRank = el("button", "ramp-step");
  stepRank.type = "button";
  stepRank.dataset.kind = "rank";
  const stepSandbox = el("div", "ramp-step");
  stepSandbox.dataset.kind = "sandbox";
  stepSandbox.hidden = true;
  const msgLine = el("div", "ramp-line ramp-msg");
  msgLine.hidden = true;
  msgLine.setAttribute("role", "status");
  msgLine.setAttribute("aria-live", "polite");
  const msgText = el("span");
  const msgClose = el("button", "", "×");
  msgClose.type = "button";
  msgClose.setAttribute("aria-label", "Close this message");
  msgLine.append(msgText, msgClose);
  const cheer = el("div", "ramp-line ramp-cheer");
  cheer.hidden = true;
  cheer.setAttribute("role", "status");
  cheer.setAttribute("aria-live", "polite");
  strip.append(stepSandbox, stepNext, stepThen, stepGoal, stepRank, cheer, msgLine);
  hudRoot.appendChild(strip);

  const panel = el("div", "econ-panel");
  panel.hidden = true;
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", "Shop, goals and records");
  hudRoot.appendChild(panel);

  const pops = el("div", "econ-pops");
  pops.setAttribute("aria-hidden", "true");
  document.body.appendChild(pops);
  const pool = [];
  for (let i = 0; i < POP_POOL; i++) {
    const p = el("div", "econ-pop");
    pops.appendChild(p);
    pool.push({ el: p, until: 0 });
  }

  // -- helpers --------------------------------------------------------
  function toast(text, kind = "info") {
    if (hud?.showToast) hud.showToast(text, kind);
  }

  let lastSentSeq = -1;
  function send(payload, why) {
    const before = connection.seq;
    let p;
    try {
      p = connection.sendCommand(payload);
    } catch (err) {
      return Promise.reject(err);
    }
    lastSentSeq = -1;
    if (connection.seq !== before) {
      lastSentSeq = connection.seq >>> 0; // only a command that went out has a reply to catch
      mySeqs.set(lastSentSeq, why);
    }
    return p;
  }

  // One message line (locked tools, buy questions, errors): one place, closes by itself or with ×.
  let msgTimer = 0;
  function showMsg(text, ms = MSG_MS) {
    if (!text) return;
    msgText.textContent = text;
    msgLine.hidden = false;
    clearTimeout(msgTimer);
    msgTimer = setTimeout(hideMsg, ms);
  }
  function hideMsg() {
    clearTimeout(msgTimer);
    msgLine.hidden = true;
  }
  msgClose.addEventListener("click", hideMsg);

  let cheerTimer = 0;
  const cheerQueue = [];
  function showCheer(text, kind = "") {
    cheerQueue.push({ text, kind });
    if (cheer.hidden) nextCheer();
  }
  function nextCheer() {
    const c = cheerQueue.shift();
    if (!c) {
      cheer.hidden = true;
      return;
    }
    cheer.textContent = c.text;
    cheer.className = `ramp-line ramp-cheer${c.kind ? ` ramp-${c.kind}` : ""}`;
    cheer.hidden = false;
    if (!prefersReducedMotion(scene)) {
      void cheer.offsetWidth;
      cheer.classList.add("ramp-in");
    }
    clearTimeout(cheerTimer);
    cheerTimer = setTimeout(nextCheer, cheerQueue.length > 2 ? 1200 : CHEER_MS);
  }

  // A short tone that rises with the size of the hit and the combo (no tone when sound is off).
  function tone(size, combo, prize) {
    const ctx = audio?.ctx;
    const dest = audio?.synth?.mixBus || audio?.synth?.masterGain;
    if (!ctx || !dest || ctx.state !== "running") return;
    try {
      const t = ctx.currentTime + 0.005;
      const notes = prize ? [0, 7, 12] : [0];
      const base = 440 * Math.pow(2, (Math.min(7, size) * 2 + Math.min(10, Math.max(0, combo - 1))) / 12);
      notes.forEach((semi, k) => {
        const o = ctx.createOscillator();
        const g = ctx.createGain();
        o.type = "triangle";
        o.frequency.value = base * Math.pow(2, semi / 12);
        const t0 = t + k * 0.07;
        g.gain.setValueAtTime(0, t0);
        g.gain.linearRampToValueAtTime(0.045, t0 + 0.01);
        g.gain.exponentialRampToValueAtTime(0.0005, t0 + 0.16);
        o.connect(g);
        g.connect(dest);
        o.start(t0);
        o.stop(t0 + 0.18);
      });
    } catch {
      // sound is a garnish: never break the HUD
    }
  }

  // -- buying -----------------------------------------------------------
  let confirmKey = null; // "tool:5" or "upgrade:pay"
  let confirmTimer = 0;
  function clearConfirm() {
    confirmKey = null;
    clearTimeout(confirmTimer);
    strip.querySelectorAll(".ramp-confirm").forEach((b) => b.classList.remove("ramp-confirm"));
    panel.querySelectorAll(".econ-confirm").forEach((b) => b.classList.remove("econ-confirm"));
    toolBar?.querySelectorAll(".tool-btn.econ-confirm").forEach((b) => b.classList.remove("econ-confirm"));
  }

  /** Buy a step ({type:"tool", id} or {type:"upgrade", key}): the first tap asks, the second buys. */
  function tryBuy(step, btn) {
    const c = model.currency;
    let name;
    let priceCents;
    let key;
    if (step.type === "tool") {
      const it = model.item(step.id);
      if (!it || it.owned) return;
      if (it.available === false) {
        showMsg(model.lockedText(step.id));
        return;
      }
      name = itemName(it.name);
      priceCents = Math.round(it.price * 100);
      key = `tool:${step.id}`;
    } else {
      const u = model.upgrades().find((x) => x.key === step.key);
      if (!u || u.price === null || u.price === undefined) return;
      name = u.name;
      priceCents = Math.round(u.price * 100);
      key = `upgrade:${step.key}`;
    }
    if (model.balanceCents < priceCents) {
      clearConfirm();
      showMsg(
        step.type === "tool"
          ? model.lockedText(step.id)
          : `${name} costs ${formatPrice(priceCents / 100, c)}. You need ${formatMoney(priceCents - model.balanceCents, c)} more. Hit Boop to earn it.`,
      );
      return;
    }
    if (confirmKey !== key) {
      clearConfirm();
      confirmKey = key;
      btn?.classList.add(btn.classList.contains("ramp-step") ? "ramp-confirm" : "econ-confirm");
      showMsg(`Buy ${name} for ${formatPrice(priceCents / 100, c)}? Tap it again to buy.`, CONFIRM_MS);
      confirmTimer = setTimeout(clearConfirm, CONFIRM_MS);
      return;
    }
    clearConfirm();
    hideMsg();
    const payload = step.type === "tool" ? { cmd: "buy", tool: step.id } : { cmd: "buy", upgrade: step.key };
    send(payload, "buy")
      .then((rep) => {
        if (rep?.ok) {
          if (step.type === "upgrade") showCheer(`${name}: level ${rep.result?.level ?? ""} bought.`.replace(" level  ", " "));
          return; // a tool: the UNLOCK event shows the toast, SCENE updates the bar
        }
        if (rep?.error === "funds") showMsg(`Not enough money for ${name} yet.`);
        else if (rep?.error) hud?.showReplyError?.(rep.error);
      })
      .catch(() => showMsg("Not connected. Try again."));
  }

  // -- rendering ------------------------------------------------------
  let lastMoneyText = "";
  let upTimer = 0;
  function renderMoney() {
    const text = formatMoney(model.balanceCents, model.currency);
    if (text === lastMoneyText) return;
    const up = lastMoneyText !== "" && model.balanceCents > 0;
    lastMoneyText = text;
    money.textContent = text;
    if (up && !prefersReducedMotion(scene)) {
      money.classList.add("econ-up");
      clearTimeout(upTimer);
      upTimer = setTimeout(() => money.classList.remove("econ-up"), 300);
    }
  }

  function setStep(btn, what, small, side, frac) {
    btn.textContent = "";
    const w = el("span", "ramp-what", what);
    if (small) w.appendChild(el("small", "", small));
    btn.append(w, el("span", "ramp-side", side || ""));
    if (frac !== null && frac !== undefined) btn.appendChild(bar(frac));
  }

  function sandboxOn() {
    return Boolean(model.data && !model.active) || Boolean(hud?.sandboxOn);
  }

  function renderStrip() {
    if (!model.data) {
      strip.hidden = true;
      return;
    }
    strip.hidden = false;
    // Keep the strip under the top bar and the world state pills (they move with the layout).
    let top = 8;
    for (const sel of [".hud-top", "#world-state-bar"]) {
      const e = document.querySelector(sel);
      if (e && !e.classList.contains("hidden") && getComputedStyle(e).display !== "none") {
        const r = e.getBoundingClientRect();
        if (r.height > 0 && r.left < 340) top = Math.max(top, r.bottom + 6);
      }
    }
    strip.style.top = `${Math.round(top)}px`;
    panel.style.top = `${Math.round(top)}px`;
    const c = model.currency;
    const sb = sandboxOn();
    stepSandbox.hidden = !sb;
    for (const b of [stepNext, stepThen, stepGoal, stepRank]) b.hidden = sb;
    if (sb) {
      stepSandbox.textContent = "";
      stepSandbox.append(el("span", "ramp-what", "Sandbox is on: every tool is free and nothing pays."));
      const off = el("button", "", "Turn off");
      off.type = "button";
      off.title = "Back to the game: money, goals and rank";
      off.addEventListener("click", () => {
        const b = document.getElementById("btn-sandbox");
        if (b) b.click();
        else send({ cmd: "set_sandbox", on: false }, "sandbox");
      });
      stepSandbox.appendChild(off);
      return;
    }
    const steps = model.nextSteps();
    const s0 = steps[0];
    const s1 = steps[1];
    if (s0) {
      setStep(
        stepNext,
        s0.affordable ? `Buy now: ${s0.label}` : `Next: ${s0.label}`,
        s0.affordable ? "Tap to buy" : `${formatMoney(s0.needCents, c)} to go`,
        formatPrice(s0.price, c),
        s0.frac,
      );
      stepNext.classList.toggle("ramp-can", s0.affordable);
      stepNext.disabled = false;
    } else {
      const top = model.topPrize();
      setStep(stepNext, "Everything is bought", top && top.available === false ? `${itemName(top.name)} comes later` : "Goals and records still pay", "", null);
      stepNext.classList.remove("ramp-can");
    }
    if (s1) {
      setStep(stepThen, `Then: ${s1.label}`, "", formatPrice(s1.price, c), s1.frac);
      stepThen.hidden = false;
    } else stepThen.hidden = true;
    const goals = model.goals();
    // The goal nearest to done (the first one on a tie): the next thing a player can get.
    const g = goals.reduce((best, x) => (!best || x.frac > best.frac + 1e-9 ? x : best), null);
    if (g) {
      const more = goals.length > 1 ? ` · ${goals.length - 1} more goals` : "";
      setStep(stepGoal, `Goal: ${g.text}`, `${g.progress}${more}`, formatMoney(model.goalPrizeCents(), c), g.frac);
      stepGoal.hidden = false;
    } else stepGoal.hidden = true;
    const rk = model.rankInfo();
    if (rk) {
      const bonus = Math.round(((model.ramp()?.pay_factor || 1) - 1) * 100);
      setStep(stepRank, `Rank ${rk.rank}`, bonus > 0 ? `All pay +${bonus} % · grows as you push Boop` : "Grows as you push Boop", `→ ${rk.rank + 1}`, rk.frac);
      stepRank.hidden = false;
    } else stepRank.hidden = true;
  }

  function renderCard() {
    if (!model.data) {
      card.hidden = true;
      renderStrip();
      return;
    }
    card.hidden = false;
    renderMoney();
    const s0 = model.active ? model.nextSteps()[0] : null;
    const canBuy = Boolean(s0 && s0.affordable);
    moreBtn.textContent = "";
    moreBtn.classList.toggle("econ-can", canBuy);
    moreBtn.append(createIconSvg("shop", "btn-icon"), document.createTextNode(canBuy ? "Shop!" : "Shop"));
    moreBtn.title = canBuy ? "You can buy something. Open the shop." : "Shop, goals and records";
    decorateTools();
    renderStrip();
    if (!panel.hidden) renderPanel();
  }

  let tab = "shop";
  const TABS = [
    ["shop", "Shop"],
    ["goals", "Goals"],
    ["book", "Records"],
    ["ways", "Ways"],
    ["save", "Save"],
  ];
  function renderPanel() {
    const scrollEl = panel.querySelector(".econ-scroll");
    const keepScroll = scrollEl && panel.dataset.tab === tab ? scrollEl.scrollTop : 0;
    panel.textContent = "";
    panel.dataset.tab = tab;
    const head = el("div", "econ-panel-head");
    const tabs = el("div", "econ-tabs");
    tabs.setAttribute("role", "tablist");
    for (const [key, label] of TABS) {
      const b = el("button", "", label);
      b.type = "button";
      b.dataset.tab = key;
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", String(tab === key));
      b.addEventListener("click", () => {
        tab = key;
        renderPanel();
      });
      tabs.appendChild(b);
    }
    const closeBtn = el("button", "econ-close", "Close");
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", "Close the panel");
    closeBtn.addEventListener("click", closePanel);
    head.append(tabs, closeBtn);
    const body = el("div", "econ-scroll");
    const sign = el("div", "econ-more-sign", "More below ↓");
    sign.hidden = true;
    panel.append(head, body, sign);
    const c = model.currency;
    if (tab === "shop") renderShop(body, c);
    else if (tab === "goals") renderGoals(body, c);
    else if (tab === "book") renderBook(body);
    else if (tab === "ways") renderWays(body);
    else renderSaveTab(body, c);
    body.scrollTop = keepScroll;
    const update = () => {
      sign.hidden = body.scrollHeight - body.clientHeight - body.scrollTop < 6;
    };
    body.addEventListener("scroll", update, { passive: true });
    requestAnimationFrame(update);
    update();
  }

  function shopRow(ul, { name, hint, owned, later, priceCents, can, extra, onBuy, mini }) {
    const li = el("li", owned ? "econ-done" : "econ-todo");
    const left = el("span", "", name);
    if (extra) left.appendChild(el("span", "econ-hint", ` ${extra}`));
    if (hint) left.appendChild(el("div", "econ-hint", hint));
    if (!owned && !later && !can && mini !== undefined) {
      const m = el("span", "econ-mini");
      const i = el("i");
      i.style.width = `${Math.round(mini * 100)}%`;
      m.appendChild(i);
      left.appendChild(m);
    }
    let right;
    if (owned) right = el("span", "econ-badge econ-owned", owned === true ? "✓ Owned" : owned);
    else if (later) right = el("span", "econ-badge econ-later", `Later · ${formatPrice(priceCents / 100, model.currency)}`);
    else if (can) {
      right = el("button", "econ-buy", `Buy ${formatPrice(priceCents / 100, model.currency)}`);
      right.type = "button";
      right.addEventListener("click", (e) => {
        e.stopPropagation();
        onBuy(right);
      });
    } else right = el("span", "econ-badge econ-locked", `🔒 ${formatPrice(priceCents / 100, model.currency)}`);
    li.append(left, right);
    ul.appendChild(li);
  }

  function renderShop(body, c) {
    const isCoarse = Boolean(hud?._isCoarsePointer);
    body.appendChild(el("div", "econ-hint", `You have ${formatMoney(model.balanceCents, c)}. ✓ = yours, 🔒 = not enough money yet.`));
    const ups = model.upgrades();
    if (ups.length) {
      body.appendChild(el("div", "econ-sec", "Upgrades"));
      const ul = el("ul", "econ-list");
      for (const u of ups) {
        const priceCents = u.price === null || u.price === undefined ? 0 : Math.round(u.price * 100);
        const top = u.price === null || u.price === undefined;
        shopRow(ul, {
          name: u.name,
          extra: `level ${u.level}${u.top ? ` of ${u.top}` : ""} · now ${u.now}`,
          hint: u.hint,
          owned: top ? "✓ Top level" : false,
          later: false,
          priceCents,
          can: !top && model.balanceCents >= priceCents,
          mini: priceCents > 0 ? Math.min(1, model.balanceCents / priceCents) : 1,
          onBuy: (b) => tryBuy({ type: "upgrade", key: u.key }, b),
        });
      }
      body.appendChild(ul);
    }
    body.appendChild(el("div", "econ-sec", "Tools and toys"));
    const ul = el("ul", "econ-list");
    for (const it of model.shop()) {
      if (it.price === 0) continue;
      const priceCents = Math.round(it.price * 100);
      shopRow(ul, {
        name: getToolLabel(it.name) || itemName(it.name),
        hint: getToolHint(it.name, { coarse: isCoarse }) || it.hint || "",
        owned: Boolean(it.owned),
        later: it.available === false,
        priceCents,
        can: !it.owned && it.available !== false && model.balanceCents >= priceCents,
        mini: Math.min(1, model.balanceCents / Math.max(1, priceCents)),
        onBuy: (b) => tryBuy({ type: "tool", id: it.id }, b),
      });
    }
    body.appendChild(ul);
  }

  function renderGoals(body, c) {
    body.appendChild(
      el("div", "econ-hint", `Goals change as you finish them. No time limit. Each goal pays ${formatMoney(model.goalPrizeCents(), c)} now.`),
    );
    const ul = el("ul", "econ-list");
    for (const g of model.goals()) {
      const li = el("li", "econ-todo");
      const left = el("span", "", g.text);
      const m = el("span", "econ-mini");
      const i = el("i");
      i.style.width = `${Math.round(g.frac * 100)}%`;
      m.appendChild(i);
      left.appendChild(m);
      li.append(left, el("span", "econ-badge econ-locked", g.progress));
      ul.appendChild(li);
    }
    body.appendChild(ul);
    const done = Number(model.ramp()?.goals_done) || 0;
    body.appendChild(el("div", "econ-hint", `Goals done so far: ${done}.`));
  }

  function renderBook(body) {
    const rk = model.rankInfo();
    if (rk) {
      const bonus = Math.round(((model.ramp()?.pay_factor || 1) - 1) * 100);
      body.appendChild(
        el(
          "div",
          "econ-hint",
          `Rank ${rk.rank}. Each push you give Boop moves you on to rank ${rk.rank + 1}. All pay is +${bonus} % for good (rank, stars and upgrades).`,
        ),
      );
    }
    body.appendChild(
      el("div", "econ-hint", "Your best in each thing. Each ★ pays once and adds to all pay. N (newton) is the unit of force: 1,000 N is a hard shove."),
    );
    const rows = model.book();
    const groups = new Map();
    for (const r of rows) {
      const g = r.group || "room";
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(r);
    }
    const modes = model.ramp()?.modes || {};
    for (const [g, list] of groups) {
      if (groups.size > 1) body.appendChild(el("div", "econ-sec", g === "room" ? "The room" : modes[g] || g));
      const ul = el("ul", "econ-list");
      for (const r of list) {
        const li = el("li", r.stars > 0 ? "econ-done" : "econ-todo");
        const left = el("span", "", r.label);
        left.appendChild(el("div", "econ-hint", r.nextText ? `Best: ${r.bestText} · next ★ at ${r.nextText}` : `Best: ${r.bestText} · all stars`));
        li.append(left, el("span", "econ-stars", stars(r.stars, r.of)));
        ul.appendChild(li);
      }
      body.appendChild(ul);
    }
  }

  function renderWays(body) {
    const d = model.discoveries();
    body.appendChild(el("div", "econ-hint", `${d.found.length} of ${d.total} ways to hit Boop found. Each new way pays once.`));
    const ul = el("ul", "econ-list");
    for (const f of [...d.found].reverse()) ul.appendChild(el("li", "econ-done", f.name));
    body.appendChild(ul);
  }

  let importArmed = false;
  function renderSaveTab(body, c) {
    const blob = model.saveBlob();
    body.appendChild(
      el(
        "div",
        "econ-hint",
        "Your money, upgrades, records and goals stay in this browser. Copy the text to keep them safe. The text also holds one line per minute of play (pay, hits, purchases, rank) and nothing about you.",
      ),
    );
    const out = el("textarea");
    out.readOnly = true;
    out.value = blob ? exportSaveText(policy.buddy !== undefined ? { ...blob, buddy: policy.buddy } : blob) : "";
    const row = el("div", "econ-row");
    const copy = el("button", "", "Copy save text");
    copy.type = "button";
    copy.addEventListener("click", () => {
      out.select();
      const done = () => showMsg("Save text copied.", 2500);
      if (navigator.clipboard?.writeText) navigator.clipboard.writeText(out.value).then(done, () => document.execCommand?.("copy"));
      else {
        document.execCommand?.("copy");
        done();
      }
    });
    row.appendChild(copy);
    body.append(out, row);

    body.appendChild(el("div", "econ-hint", "Load a save from text. It replaces money, records and goals. Bought things stay."));
    const inp = el("textarea");
    inp.placeholder = "Paste save text here";
    const row2 = el("div", "econ-row");
    const load = el("button", "", importArmed ? "Tap again to load" : "Load save text");
    load.type = "button";
    load.addEventListener("click", () => {
      let parsed;
      try {
        parsed = parseSaveText(inp.value);
      } catch (err) {
        showMsg(String(err?.message || err));
        return;
      }
      if (!importArmed) {
        importArmed = true;
        load.textContent = "Tap again to load";
        setTimeout(() => {
          importArmed = false;
          load.textContent = "Load save text";
        }, CONFIRM_MS);
        return;
      }
      importArmed = false;
      importSave(parsed);
    });
    row2.appendChild(load);
    const backup = policy.backup();
    if (backup) {
      const b = el("button", "", `Load the backup (earned ${formatMoney(backup.earned_cents || 0, c)})`);
      b.type = "button";
      b.addEventListener("click", () => importSave(backup));
      row2.appendChild(b);
    }
    body.append(inp, row2);
  }

  function importSave(blob) {
    send({ cmd: "restore_economy", save: blob, replace: true }, "import")
      .then((rep) => {
        if (rep?.ok) {
          if (blob && typeof blob.buddy === "object") policy.setBuddy(blob.buddy);
          showMsg("Save loaded.", 2500);
        } else showMsg("This save could not be loaded.");
      })
      .catch(() => showMsg("Not connected. Try again."));
  }

  function openPanel(which) {
    if (which) tab = which;
    panel.hidden = false;
    moreBtn.setAttribute("aria-expanded", "true");
    hud?.hideToast?.();
    if (hud?.settingsOpen) hud.setSettingsVisible(false);
    renderPanel();
  }
  function closePanel() {
    panel.hidden = true;
    moreBtn.setAttribute("aria-expanded", "false");
  }

  // -- the tool bar: prices on locked tools ---------------------------
  function decorateTools() {
    if (!toolBar) return;
    const active = model.active && !hud?.sandboxOn;
    toolBar.querySelectorAll(".tool-btn").forEach((btn) => {
      const id = Number(btn.dataset.toolId);
      const it = model.item(id);
      const locked = btn.dataset.locked === "1";
      let tag = btn.querySelector(".econ-price");
      const want = active && locked && it ? formatPrice(it.price, model.currency) : "";
      if (want) {
        if (!tag) {
          tag = el("span", "econ-price");
          btn.appendChild(tag);
        }
        if (tag.textContent !== want) tag.textContent = want;
        const title = model.lockedText(id);
        if (btn.title !== title) btn.title = title;
      } else if (tag) {
        tag.remove();
      }
      const canAfford = active && locked && it && it.available !== false && model.balanceCents >= Math.round(it.price * 100);
      if (btn.classList.contains("econ-next-tool") !== Boolean(canAfford)) {
        btn.classList.toggle("econ-next-tool", Boolean(canAfford));
      }
      if (it?.hint && !locked && !btn.title.includes(it.hint)) btn.title = `${btn.title} · ${it.hint}`;
    });
  }

  if (toolBar) {
    new MutationObserver(() => decorateTools()).observe(toolBar, { childList: true, subtree: true });
    toolBar.addEventListener(
      "click",
      (e) => {
        const btn = e.target?.closest?.(".tool-btn");
        if (!btn || btn.dataset.locked !== "1" || !model.active || hud?.sandboxOn) return;
        const id = Number(btn.dataset.toolId);
        if (!model.item(id)) return;
        e.stopPropagation();
        e.preventDefault();
        tryBuy({ type: "tool", id }, btn);
      },
      true,
    );
  }

  stepNext.addEventListener("click", () => {
    const s = model.nextSteps()[0];
    if (!s) return openPanel("shop");
    if (!s.affordable) {
      openPanel("shop");
      return;
    }
    tryBuy(s, stepNext);
  });
  stepThen.addEventListener("click", () => openPanel("shop"));
  stepGoal.addEventListener("click", () => openPanel("goals"));
  stepRank.addEventListener("click", () => openPanel("book"));

  moreBtn.addEventListener("click", () => {
    if (panel.hidden) openPanel();
    else closePanel();
  });

  // Keyboard shortcut on a locked tool: say the price in the message line.
  if (hud && typeof hud.activateToolById === "function") {
    const orig = hud.activateToolById.bind(hud);
    hud.activateToolById = (toolId) => {
      const locked = !hud.sandboxOn && hud.unlockedSet && !hud.unlockedSet.has(toolId);
      if (locked && model.active && model.item(toolId)) {
        showMsg(model.lockedText(toolId));
        return;
      }
      orig(toolId);
    };
  }

  // -- pops -------------------------------------------------------------
  let popIdx = 0;
  // Stars that come together (one act can reach several) share one pop: "+$0.90 3 new stars".
  let starRun = { at: -1e9, n: 0, cents: 0, slot: null };
  function showPop(r) {
    if (!r || r.amountCents <= 0 || !scene?.projectToScreen) return;
    const p = scene.projectToScreen(r.pos[0], r.pos[1], r.pos[2]);
    if (!Number.isFinite(p?.x) || !Number.isFinite(p?.y)) return;
    const now = performance.now();
    let slot;
    let t = popText(r, model.currency, model.sizeWords());
    if (r.kind === "star" && starRun.slot && now - starRun.at < STAR_JOIN_MS) {
      starRun = { at: now, n: starRun.n + 1, cents: starRun.cents + r.amountCents, slot: starRun.slot };
      slot = starRun.slot;
      t = { ...t, main: `+${formatMoney(starRun.cents, model.currency)}`, word: `${starRun.n} new stars` };
    } else {
      slot = pool[popIdx];
      popIdx = (popIdx + 1) % pool.length;
      starRun = r.kind === "star" ? { at: now, n: 1, cents: r.amountCents, slot } : { at: -1e9, n: 0, cents: 0, slot: null };
    }
    const e = slot.el;
    e.className = "econ-pop";
    e.dataset.size = String(t.size);
    e.textContent = t.main;
    // A space between the parts, so a screen reader and a copy read words, not "+$2.18Bump".
    if (t.word) e.append(" ", el("b", "", t.word));
    if (t.tags.length) e.append(" ", el("small", "", t.tags.join(" · ")));
    const still = prefersReducedMotion(scene);
    e.style.transition = "none";
    // Keep the whole pop on screen: clamp by its own size.
    const half = (e.offsetWidth || 120) / 2 + 8;
    const tall = (e.offsetHeight || 20) + 8;
    const w = window.innerWidth || 0;
    const h = window.innerHeight || 0;
    const x = Math.min(Math.max(p.x, half), Math.max(half, w - half));
    const y = Math.min(Math.max(p.y, tall + 30), Math.max(tall, h - 8));
    e.style.left = `${x}px`;
    e.style.top = `${y}px`;
    e.style.opacity = "1";
    e.style.transform = "translate(-50%, -100%)";
    void e.offsetWidth; // start the fade from here
    const ms = POP_MS + Math.min(7, t.size) * 90;
    e.style.transition = still ? `opacity ${ms}ms ease-in` : `opacity ${ms}ms ease-in, transform ${ms}ms ease-out`;
    e.style.opacity = "0";
    if (!still) e.style.transform = `translate(-50%, calc(-100% - ${22 + t.size * 3}px))`;
  }

  function cheerFor(r) {
    const c = model.currency;
    if (r.kind === "goal") showCheer(`Goal done! +${formatMoney(r.amountCents, c)}. A new goal is up.`);
    else if (r.kind === "star") {
      const n = starRun.n > 1 ? starRun.n : 1;
      const cents = n > 1 ? starRun.cents : r.amountCents;
      showCheer(`${n > 1 ? `${n} stars` : "A star"} in your record book! +${formatMoney(cents, c)}`);
    }
    else if (r.kind === "rank") {
      const rk = model.rankInfo();
      showCheer(`Rank up${rk ? ` to ${rk.rank + 1}` : ""}! All pay is higher for good. +${formatMoney(r.amountCents, c)}`, "rank");
    }
  }

  // -- wiring -------------------------------------------------------------
  const origHello = connection.onHello;
  connection.onHello = (hello) => {
    origHello?.(hello);
    const cmd = policy.onHello();
    if (cmd) {
      send(cmd, "restore")
        .then((rep) => {
          policy.onRestoreReply();
          if (!rep?.ok) showMsg("The saved money could not be loaded. It is kept as a backup.");
        })
        .catch(() => policy.onRestoreReply());
      restoreSeq = lastSentSeq;
    }
  };

  const origScene = connection.onScene;
  connection.onScene = (sceneMsg) => {
    origScene?.(sceneMsg);
    if (sceneMsg && sceneMsg.economy && model.applyScene(sceneMsg.economy)) {
      policy.onSave(sceneMsg.economy.save);
      renderCard();
    }
  };

  const origReply = connection.onReply;
  connection.onReply = (reply) => {
    const seq = Number(reply?.seq) >>> 0;
    if (mySeqs.has(seq)) {
      mySeqs.delete(seq);
      if (seq === restoreSeq) {
        restoreSeq = -1;
        policy.onRestoreReply();
      }
      return; // this module's own promise handles it
    }
    origReply?.(reply);
  };

  let stripTimer = 0;
  const origEvent = state.onEvent;
  state.onEvent = (ev, snap) => {
    origEvent?.(ev, snap);
    if (ev?.type !== EVENT_TYPE.REWARD) return;
    const r = model.applyEvent(ev);
    if (!r) return;
    renderMoney();
    showPop(r);
    const prize = r.kind === "goal" || r.kind === "star" || r.kind === "rank";
    if (r.amountCents > 0) tone(prize ? 5 : r.size, r.combo, prize);
    if (prize) cheerFor(r);
    // The bars move with each hit: redraw the strip at most 5 times a second.
    if (!stripTimer) {
      stripTimer = setTimeout(() => {
        stripTimer = 0;
        renderStrip();
        moreBtnState();
      }, 200);
    }
    for (const cb of listeners) {
      try {
        cb(r);
      } catch {
        // a listener must not break the HUD
      }
    }
  };

  function moreBtnState() {
    const s0 = model.active ? model.nextSteps()[0] : null;
    const canBuy = Boolean(s0 && s0.affordable);
    if (moreBtn.classList.contains("econ-can") !== canBuy) renderCard();
  }

  window.addEventListener?.("resize", () => renderStrip());

  // The hook for the mind (client/src/mind.js) and for tests. Nothing in the
  // mind uses it yet: docs/GAME.md, "The mind hook".
  const api = {
    model,
    policy,
    /** @param {(reward: ReturnType<typeof import("./economy.js").decodeReward>) => void} cb */
    onReward(cb) {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    /** Keep Boop's own state (mood, memory) in the save, next to the money. */
    setBuddyState(obj) {
      policy.setBuddy(obj);
    },
    exportText() {
      const blob = model.saveBlob();
      return blob ? exportSaveText(policy.buddy !== undefined ? { ...blob, buddy: policy.buddy } : blob) : "";
    },
    importText(text) {
      importSave(parseSaveText(text));
    },
    openPanel,
    closePanel,
    /** For tests: the message line and the cheer line now. */
    lines() {
      return { msg: msgLine.hidden ? "" : msgText.textContent, cheer: cheer.hidden ? "" : cheer.textContent };
    },
  };
  try {
    window.__squishyEconomy = api;
  } catch {
    // no window (tests)
  }
  void toast; // kept for the toast style of other modules
  return api;
}

function safeLocalStorage() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}
