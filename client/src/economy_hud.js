// The force economy on screen (docs/GAME.md). Mounted from main.js with one call.
//
// It adds, from this module only:
// - a money card above the tool bar: money, the next thing to buy and its price,
//   the best records, and a button for the panel (shop, ways found, challenges,
//   records, save as text);
// - a small pop at the impact point of each reward: "+$1.20 · 3.4 kN";
// - a price on each locked tool button, and buy on a second tap.
//
// The view never moves: no camera shake, zoom or tilt, and no full-screen
// flash. The pops are small and local, and they do not rise when the player
// asks for reduced motion.

import { getLockedToolHint, getToolHint, getToolLabel } from "./controls_logic.js";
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
const CONFIRM_MS = 3000;

const CSS = `
.econ-card{position:relative;display:inline-flex;flex-wrap:nowrap;align-items:center;justify-content:center;gap:4px 8px;
  flex-shrink:0;max-width:44vw;padding:3px 8px;border-radius:10px;background:rgba(255,255,255,0.9);
  backdrop-filter:blur(10px);border:1px solid rgba(24,34,52,0.12);box-shadow:0 4px 14px rgba(24,34,52,0.08);
  font-size:12px;color:#182234;pointer-events:auto;white-space:nowrap}
.econ-card[hidden]{display:none}
.econ-money{font-weight:800;font-size:14px;font-variant-numeric:tabular-nums;color:#0f766e;text-align:right}
.econ-money.econ-up{color:#059669}
.econ-next{border:0;background:none;padding:2px 4px;font:inherit;font-size:11.5px;color:#182234;cursor:pointer;border-radius:6px;max-width:210px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.econ-next.econ-can{font-weight:700;color:#047857;background:rgba(16,185,129,0.12)}
.econ-next.econ-confirm{background:rgba(16,185,129,0.25)}
.econ-best{display:none;color:#475569;font-variant-numeric:tabular-nums}
.econ-more{display:inline-flex;align-items:center;gap:5px;border:1px solid rgba(24,34,52,0.16);background:#fff;border-radius:999px;padding:3px 9px;font:inherit;font-weight:700;cursor:pointer;color:#0f172a;white-space:nowrap}
.econ-more[aria-expanded="true"]{background:#0f766e;color:#fff;border-color:#0f766e}
@media (min-width:1500px){.econ-best{display:inline}}
@media (pointer:coarse),(max-width:900px){.econ-more,.econ-tabs button,.econ-panel .econ-row button{min-height:44px;min-width:44px;padding-left:10px;padding-right:10px}.econ-next{display:none}.econ-card{padding:2px 4px;gap:4px;max-width:none}}
@media (max-width:560px){.econ-card{padding:2px 4px;gap:4px;font-size:11.5px}.econ-money{font-size:12.5px}}
.econ-panel{position:fixed;left:50%;bottom:calc(94px + env(safe-area-inset-bottom, 0px));transform:translateX(-50%);width:min(420px,calc(100vw - 16px));
  max-height:min(54vh,420px);overflow:auto;background:#fff;color:#182234;border-radius:12px;padding:10px 12px;
  border:1px solid rgba(24,34,52,0.12);box-shadow:0 8px 24px rgba(15,23,42,0.18);font-size:12.5px;text-align:left;z-index:45;white-space:normal;pointer-events:auto}
.econ-panel[hidden]{display:none}
.econ-panel-head{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:8px}
.econ-tabs{display:flex;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;gap:4px;flex:1 1 auto}
.econ-tabs::-webkit-scrollbar{display:none}
.econ-tabs button{border:1px solid rgba(24,34,52,0.12);background:#f1f5f9;border-radius:999px;padding:3px 9px;font:inherit;font-size:11.5px;cursor:pointer;color:#182234;white-space:nowrap;flex-shrink:0}
.econ-tabs button[aria-selected="true"]{background:#0f766e;color:#fff;border-color:#0f766e}
.econ-close{appearance:none;border:0;background:transparent;color:#475569;font-size:22px;line-height:1;min-width:36px;min-height:36px;border-radius:8px;cursor:pointer;flex-shrink:0;display:inline-flex;align-items:center;justify-content:center}
.econ-close:hover{background:rgba(24,34,52,0.08);color:#0f172a}
.econ-list{list-style:none;margin:0;padding:0}
.econ-list li{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:5px 0;border-bottom:1px solid rgba(24,34,52,0.06)}
.econ-list li.econ-done{color:#047857}
.econ-list li.econ-todo{color:#64748b}
.econ-list li.econ-is-next{font-weight:700;color:#047857}
.econ-hint{color:#64748b;font-size:11.5px}
.econ-panel textarea{width:100%;min-height:64px;font:11px Consolas,monospace;margin:4px 0}
.econ-panel .econ-row{display:flex;gap:6px;flex-wrap:wrap;margin:4px 0}
.econ-panel .econ-row button{border:1px solid rgba(24,34,52,0.15);background:#fff;border-radius:6px;padding:3px 9px;font:inherit;cursor:pointer}
.econ-price{margin-left:4px;font-size:10px;font-weight:800;color:#047857;background:rgba(16,185,129,0.14);border-radius:5px;padding:0 4px}
.tool-btn.econ-next-tool{outline:2px solid rgba(16,185,129,0.55);outline-offset:1px}
.tool-btn.econ-confirm{outline:2px solid #059669}
.econ-pops{position:fixed;inset:0;pointer-events:none;z-index:30;overflow:hidden}
.econ-pop{position:fixed;left:0;top:0;transform:translate(-50%,-100%);white-space:nowrap;font-weight:800;font-size:13px;
  color:#0f172a;background:rgba(255,255,255,0.9);border:1px solid rgba(15,118,110,0.35);border-radius:999px;padding:1px 8px;
  opacity:0;font-variant-numeric:tabular-nums}
.econ-pop.econ-new{border-color:#10b981}
.econ-pop.econ-record{border-color:#d97706;color:#92400e}
.econ-pop small{font-weight:700;font-size:10.5px;color:#475569;margin-left:5px}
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

/**
 * Mount the economy HUD. Call once, after main.js set its connection
 * callbacks and `state.onEvent`: this chains them.
 * @param {{connection:any, state:any, scene:any, hud:any, storage?:Storage}} deps
 */
export function mountEconomyHud({ connection, state, scene, hud, storage }) {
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
  const nextBtn = el("button", "econ-next", "");
  nextBtn.type = "button";
  nextBtn.setAttribute("aria-live", "polite");
  const best = el("span", "econ-best", "");
  const moreBtn = el("button", "econ-more", "Ways 0/0");
  moreBtn.type = "button";
  moreBtn.setAttribute("aria-expanded", "false");
  const panel = el("div", "econ-panel");
  panel.hidden = true;
  card.append(money, nextBtn, best, moreBtn);

  const toolBar = document.getElementById("tool-bar");
  const hudRoot = document.getElementById("hud-root") || document.body;
  const dock = toolBar?.parentElement || hudRoot;
  if (toolBar) dock.insertBefore(card, toolBar);
  else dock.appendChild(card);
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

  let confirmId = null;
  let confirmTimer = 0;
  function clearConfirm() {
    confirmId = null;
    clearTimeout(confirmTimer);
    nextBtn.classList.remove("econ-confirm");
    nextBtn.textContent = model.nextLine();
    toolBar?.querySelectorAll(".tool-btn.econ-confirm").forEach((b) => b.classList.remove("econ-confirm"));
  }

  /** First tap asks, second tap buys. */
  function tryBuy(id, btn) {
    const it = model.item(id);
    if (!it || it.owned) return;
    const c = model.currency;
    if (it.available === false) {
      toast(`${itemName(it.name)} comes later.`);
      return;
    }
    const priceCents = Math.round(it.price * 100);
    if (model.balanceCents < priceCents) {
      clearConfirm();
      toast(model.lockedText(id));
      hud?.showToolHintText?.(
        getLockedToolHint(it.name, {
          price: it.price,
          currency: c,
          affordable: false,
          coarse: hud?._isCoarsePointer,
        }),
        3400
      );
      return;
    }
    if (confirmId !== id) {
      clearConfirm();
      confirmId = id;
      const ask = `Buy ${itemName(it.name)} for ${formatPrice(it.price, c)}? Tap again.`;
      btn?.classList.add("econ-confirm");
      if (btn === nextBtn) nextBtn.textContent = ask;
      else toast(ask);
      hud?.showToolHintText?.(
        getLockedToolHint(it.name, {
          price: it.price,
          currency: c,
          affordable: true,
          coarse: hud?._isCoarsePointer,
        }),
        CONFIRM_MS
      );
      confirmTimer = setTimeout(clearConfirm, CONFIRM_MS);
      return;
    }
    clearConfirm();
    send({ cmd: "buy", tool: id }, "buy")
      .then((rep) => {
        if (rep?.ok) return; // the UNLOCK event shows the toast, SCENE updates the bar
        if (rep?.error === "funds") toast(model.lockedText(id), "error");
        else if (rep?.error) hud?.showReplyError?.(rep.error);
      })
      .catch(() => toast("Not connected. Try again.", "error"));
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

  function renderCard() {
    if (!model.data) {
      card.hidden = true;
      return;
    }
    card.hidden = false;
    renderMoney();
    const n = model.active ? model.next() : null;
    if (confirmId === null) {
      if (!model.active) {
        nextBtn.textContent = "Sandbox: free play";
      } else if (n) {
        nextBtn.textContent = n.affordable
          ? `Buy ${getToolLabel(n.item.name)} (${formatPrice(n.item.price, model.currency)})`
          : `Next: ${getToolLabel(n.item.name)} ${formatPrice(n.item.price, model.currency)}`;
      } else {
        nextBtn.textContent = "All tools owned";
      }
    }
    nextBtn.classList.toggle("econ-can", Boolean(n && n.affordable));
    nextBtn.disabled = !n;
    best.textContent = model.active ? model.recordsLine() : "";
    const canBuyNext = Boolean(n && n.affordable);
    moreBtn.textContent = "";
    moreBtn.classList.toggle("econ-can", canBuyNext);
    moreBtn.append(
      createIconSvg("shop", "btn-icon"),
      document.createTextNode(canBuyNext ? "Shop!" : "Shop")
    );
    decorateTools();
    if (!panel.hidden) renderPanel();
  }

  let tab = "shop";
  function renderPanel() {
    panel.textContent = "";
    const head = el("div", "econ-panel-head");
    const tabs = el("div", "econ-tabs");
    tabs.setAttribute("role", "tablist");
    for (const [key, label] of [
      ["shop", "Shop"],
      ["ways", "Ways"],
      ["challenges", "Goals"],
      ["records", "Best"],
      ["save", "Save"],
    ]) {
      const b = el("button", "", label);
      b.type = "button";
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", String(tab === key));
      b.addEventListener("click", () => {
        tab = key;
        renderPanel();
      });
      tabs.appendChild(b);
    }
    const closeBtn = el("button", "econ-close", "\u00d7");
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", "Close shop");
    closeBtn.addEventListener("click", () => {
      panel.hidden = true;
      moreBtn.setAttribute("aria-expanded", "false");
    });
    head.append(tabs, closeBtn);
    panel.appendChild(head);
    const c = model.currency;
    if (tab === "shop") {
      const ul = el("ul", "econ-list");
      const isCoarse = Boolean(hud?._isCoarsePointer);
      for (const it of model.shop()) {
        if (it.price === 0) continue;
        const canAfford = !it.owned && it.available !== false && model.balanceCents >= Math.round(it.price * 100);
        const li = el(
          "li",
          it.owned ? "econ-done" : canAfford ? "econ-is-next" : "econ-todo"
        );
        const displayName = getToolLabel(it.name) || itemName(it.name);
        const left = el("span", "", displayName);
        const hintText = getToolHint(it.name, { coarse: isCoarse }) || it.hint || "";
        const hint = el("div", "econ-hint", hintText);
        left.appendChild(hint);
        const right = el(
          "span",
          "",
          it.owned
            ? "Owned"
            : it.available === false
              ? `${formatPrice(it.price, c)} · later`
              : canAfford
                ? `Buy ${formatPrice(it.price, c)}`
                : formatPrice(it.price, c),
        );
        li.append(left, right);
        if (!it.owned && it.available !== false) {
          li.style.cursor = "pointer";
          li.addEventListener("click", () => tryBuy(it.id, null));
        }
        ul.appendChild(li);
      }
      panel.appendChild(ul);
    } else if (tab === "ways") {
      const d = model.discoveries();
      panel.appendChild(el("div", "econ-hint", `${d.found.length} of ${d.total} found. A new way pays once.`));
      const ul = el("ul", "econ-list");
      for (const f of [...d.found].reverse()) ul.appendChild(el("li", "econ-done", f.name));
      panel.appendChild(ul);
    } else if (tab === "challenges") {
      panel.appendChild(el("div", "econ-hint", "Optional goals. No time limit. Each pays once."));
      const ul = el("ul", "econ-list");
      for (const ch of model.challenges()) {
        const li = el("li", ch.done ? "econ-done" : "econ-todo");
        li.append(el("span", "", ch.name), el("span", "", ch.done ? "Done" : ""));
        ul.appendChild(li);
      }
      panel.appendChild(ul);
    } else if (tab === "records") {
      const ul = el("ul", "econ-list");
      const recs = model.records();
      if (!recs.length) panel.appendChild(el("div", "econ-hint", "No records yet. Hit Boop hard."));
      for (const r of recs) {
        const li = el("li");
        li.append(el("span", "", r.label), el("span", "", r.text));
        ul.appendChild(li);
      }
      panel.appendChild(ul);
    } else {
      renderSaveTab(c);
    }
  }

  let importArmed = false;
  function renderSaveTab(c) {
    const blob = model.saveBlob();
    panel.appendChild(el("div", "econ-hint", "Your money, records and ways found stay in this browser. Copy the text to keep them safe."));
    const out = el("textarea");
    out.readOnly = true;
    out.value = blob ? exportSaveText(policy.buddy !== undefined ? { ...blob, buddy: policy.buddy } : blob) : "";
    const row = el("div", "econ-row");
    const copy = el("button", "", "Copy save text");
    copy.type = "button";
    copy.addEventListener("click", () => {
      out.select();
      const done = () => toast("Save text copied.");
      if (navigator.clipboard?.writeText) navigator.clipboard.writeText(out.value).then(done, () => document.execCommand?.("copy"));
      else {
        document.execCommand?.("copy");
        done();
      }
    });
    row.appendChild(copy);
    panel.append(out, row);

    panel.appendChild(el("div", "econ-hint", "Load a save from text. It replaces money, records and ways found. Bought things stay."));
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
        toast(String(err?.message || err), "error");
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
    panel.append(inp, row2);
  }

  function importSave(blob) {
    send({ cmd: "restore_economy", save: blob, replace: true }, "import")
      .then((rep) => {
        if (rep?.ok) {
          if (blob && typeof blob.buddy === "object") policy.setBuddy(blob.buddy);
          toast("Save loaded.", "unlock");
        } else toast("This save could not be loaded.", "error");
      })
      .catch(() => toast("Not connected. Try again.", "error"));
  }

  // -- the tool bar: prices on locked tools ---------------------------
  function decorateTools() {
    if (!toolBar) return;
    const active = model.active && !hud?.sandboxOn;
    const nextId = model.data?.next;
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
        tryBuy(id, btn);
      },
      true,
    );
  }

  nextBtn.addEventListener("click", () => {
    const n = model.next();
    if (n) tryBuy(n.item.id, nextBtn);
  });

  moreBtn.addEventListener("click", () => {
    panel.hidden = !panel.hidden;
    moreBtn.setAttribute("aria-expanded", String(!panel.hidden));
    if (!panel.hidden) {
      hud?.hideToast?.();
      if (hud?.settingsOpen) hud.setSettingsVisible(false);
      renderPanel();
    }
  });

  // Keyboard shortcut on a locked tool: say the price instead of "locked".
  if (hud && typeof hud.activateToolById === "function") {
    const orig = hud.activateToolById.bind(hud);
    hud.activateToolById = (toolId) => {
      const locked = !hud.sandboxOn && hud.unlockedSet && !hud.unlockedSet.has(toolId);
      if (locked && model.active && model.item(toolId)) {
        toast(model.lockedText(toolId));
        return;
      }
      orig(toolId);
    };
  }

  // -- pops -------------------------------------------------------------
  let popIdx = 0;
  function showPop(r) {
    if (!r || r.amountCents <= 0 || !scene?.projectToScreen) return;
    const p = scene.projectToScreen(r.pos[0], r.pos[1], r.pos[2]);
    if (!Number.isFinite(p?.x) || !Number.isFinite(p?.y)) return;
    const slot = pool[popIdx];
    popIdx = (popIdx + 1) % pool.length;
    const t = popText(r, model.currency);
    const e = slot.el;
    e.className = "econ-pop";
    if (r.isNew) e.classList.add("econ-new");
    if (r.isRecord) e.classList.add("econ-record");
    e.textContent = t.main;
    if (t.tags.length) e.appendChild(el("small", "", t.tags.join(" · ")));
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
    e.style.transition = still ? `opacity ${POP_MS}ms ease-in` : `opacity ${POP_MS}ms ease-in, transform ${POP_MS}ms ease-out`;
    e.style.opacity = "0";
    if (!still) e.style.transform = "translate(-50%, calc(-100% - 26px))";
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
          if (!rep?.ok) toast("The saved money could not be loaded. It is kept as a backup.", "error");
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

  const origEvent = state.onEvent;
  state.onEvent = (ev, snap) => {
    origEvent?.(ev, snap);
    if (ev?.type !== EVENT_TYPE.REWARD) return;
    const r = model.applyEvent(ev);
    if (!r) return;
    renderMoney();
    showPop(r);
    for (const cb of listeners) {
      try {
        cb(r);
      } catch {
        // a listener must not break the HUD
      }
    }
  };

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
  };
  try {
    window.__squishyEconomy = api;
  } catch {
    // no window (tests)
  }
  return api;
}

function safeLocalStorage() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}
