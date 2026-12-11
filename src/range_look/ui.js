/**
 * The Range's interface: the one calm bar (2026-12-08).
 *
 * client/src/range_mode.js builds the controls and owns what they do. This module gives them the
 * family's look (range_look/ui_css.js) and their places:
 *
 * - What a player needs during a run stays in the bar: Room, Stages, Shop, the stage's name and
 *   goal, the course map and the distance, the aim's numbers, Back to Boop, the launcher, the money.
 * - What he chooses before a launch and then leaves goes in the loadout panel (one button in the
 *   bar): the free loadout of a long course (power, wings, armor) and his material. Each button keeps
 *   its id and its action.
 * - The launcher switch is a choice of two devices: a mark and a name for each. The keys 1 and 2
 *   still pick them (the numbers were in the bar and read as the launcher's tier).
 * - The page's own sound, settings and help buttons are marks at the right end of the same band.
 *   The volume slider and the frame-rate switch are in Settings (and M and F3 still work).
 * - The pay log's newest line sits in the bar beside the money.
 * - A first-time cue is a gold dot on a button, with one pulse: on Loadout when it first shows, and
 *   on Stages when the six stages are clear and the player did not open a long stage yet. The stage
 *   list has a group for the long stages, and the card of the last stage's clear offers them.
 *
 * No control moves over the play space, and no key changes.
 */

import { rangeCss } from "./ui_css.js";
import { blobArt, glyph, glyphMask } from "./ui_icons.js";

/** The CSS of the bar, the card, the stage list and the loadout panel (range_mode.js puts it in the page). */
export const RANGE_CSS = rangeCss({ sound: glyphMask("sound"), mute: glyphMask("mute"), gear: glyphMask("gear"), help: glyphMask("help") });

/** The words of the loadout panel (plain). */
export const KIT_WORDS = Object.freeze({ button: "Loadout", title: "Loadout", body: "Body" });

/**
 * The words of the stages past the track (plain). They say nothing of gear: each of these stages uses
 * the player's own kit since the progression (server/range_flight.py "free_kit": False).
 */
export const LONG_WORDS = Object.freeze({ head: "More stages", hint: "Play them at any time.", card: "Next: the first long stage." });

/** The words of the replay control on the card (the key is V: range_mode.js). */
export const REPLAY_WORDS = Object.freeze({ button: "Replay", key: "V", title: "See the last moments again, slow (key V)" });

/** The cues that the player saw (this browser): {loadout: 1, long: 1}. Apart from the game's save. */
export const CUES_KEY = "squishy_range_look_cues_v1";

/**
 * Which first-time cues show now. ``seen``: the saved cues; ``hasKit``: the Loadout button shows;
 * ``allClear``: the last stage is clear; ``course``: the player is on a long stage.
 * Returns {loadout, long}.
 */
export function cuesNow(seen, { hasKit = false, allClear = false, course = "" } = {}) {
  return { loadout: Boolean(hasKit) && !seen?.loadout, long: Boolean(allClear) && !course && !seen?.long };
}

function readCues() {
  try {
    const v = JSON.parse(window.localStorage.getItem(CUES_KEY) || "{}");
    return v && typeof v === "object" ? v : {};
  } catch {
    return {};
  }
}

function writeCues(v) {
  try {
    window.localStorage.setItem(CUES_KEY, JSON.stringify(v));
  } catch {
    // No storage: the cue shows again on the next page load
  }
}

/** Put a line mark at the start of a control. ``text``: new words for it (its other children stay). */
function lead(el, name, text = null) {
  if (!el) return;
  if (text != null) {
    for (const n of Array.from(el.childNodes)) if (n.nodeType === 3) n.remove();
    el.prepend(el.ownerDocument.createTextNode(text));
  }
  const holder = el.ownerDocument.createElement("span");
  holder.innerHTML = glyph(name);
  el.prepend(holder.firstChild);
}

/**
 * Dress the bar. ``p``: the parts that range_mode.js made: {strip, drawer, backBtn, stagesBtn, shopBtn,
 * slingBtn, cannonBtn, homeBtn, matGroup, matBtns, matColours, loadout, log, pill, card, stageBox}.
 * Returns {sync(info), closePanels(), kitBtn, kit}: ``sync`` after each change of the bar's state,
 * with ``info``: {allClear, course} (cuesNow).
 */
export function dressRangeUi(p) {
  const doc = p.strip.ownerDocument;
  const make = (tag, cls, text) => {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };

  // The marks on the bar's controls
  lead(p.backBtn, "back", "Room");
  lead(p.stagesBtn, "stages");
  lead(p.shopBtn, "shop");
  lead(p.homeBtn, "boop");
  p.matBtns?.forEach((b, i) => {
    const sw = b.querySelector(".rg-swatch");
    const holder = make("span");
    holder.innerHTML = blobArt(p.matColours?.[i] || "#ffffff");
    if (sw) sw.replaceWith(holder.firstChild);
  });
  // The launcher switch: two devices. The key's number is not in the bar (it read as a tier)
  for (const [b, name, key] of [
    [p.slingBtn, "sling", "1"],
    [p.cannonBtn, "cannon", "2"],
  ]) {
    if (!b) continue;
    b.querySelector("kbd")?.remove();
    b.title = `${b.textContent.trim()} (key ${key})`;
    lead(b, name);
  }

  // The loadout: one button in the bar, and a panel under it with the long course's free loadout and his material
  const kitBtn = make("button", "rg-btn", KIT_WORDS.button);
  kitBtn.type = "button";
  kitBtn.id = "btn-range-loadout";
  kitBtn.hidden = true;
  kitBtn.setAttribute("aria-expanded", "false");
  lead(kitBtn, "kit");
  const kit = make("div", "rg-kit");
  kit.id = "range-loadout";
  kit.hidden = true;
  kit.setAttribute("role", "dialog");
  kit.setAttribute("aria-label", KIT_WORDS.title);
  kit.appendChild(make("h3", "", KIT_WORDS.title));
  const marks = { Power: "power", Wings: "wing", Armor: "armor" };
  for (const lbl of p.loadout.querySelectorAll(".rg-llbl")) {
    const name = marks[lbl.textContent.trim()];
    if (name) lead(lbl, name);
  }
  const matRow = make("div", "rg-kit-row");
  const matLbl = make("span", "rg-llbl", KIT_WORDS.body);
  lead(matLbl, "body");
  matRow.append(matLbl, p.matGroup);
  kit.append(p.loadout, matRow);
  (p.launcherGroup || p.pill.el).after(kitBtn);
  doc.body.appendChild(kit);

  // The pay log's newest line: in the bar, left of the money
  if (p.log) p.pill.el.before(p.log);

  // The card's line for the long stages (the card's own data-long shows it: range_mode.js renderCard)
  const actions = p.card?.querySelector(".rg-actions");
  if (actions) actions.before(make("div", "rg-card-note", LONG_WORDS.card));
  // The replay: a quiet control under the card's two actions (the V key does the same)
  if (actions && p.replay) {
    const rb = make("button", "rg-btn rg-replay-btn", REPLAY_WORDS.button);
    rb.type = "button";
    rb.id = "btn-range-replay";
    rb.title = REPLAY_WORDS.title;
    lead(rb, "replay");
    rb.appendChild(make("kbd", "", REPLAY_WORDS.key));
    rb.addEventListener("click", () => p.replay());
    actions.after(rb);
  }

  // The first-time cues: a gold dot on a button
  const seen = readCues();
  let cues = { loadout: false, long: false };
  const dot = (btn, on) => {
    if (!btn) return;
    const have = btn.querySelector("i.rg-cue");
    if (on && !have) btn.appendChild(make("i", "rg-cue"));
    else if (!on && have) have.remove();
  };
  const saw = (name) => {
    if (seen[name]) return;
    seen[name] = 1;
    writeCues(seen);
  };

  const place = () => {
    const r = kitBtn.getBoundingClientRect();
    const w = kit.offsetWidth || 452;
    const vw = doc.documentElement.clientWidth || 1280;
    kit.style.left = `${Math.round(Math.max(12, Math.min(vw - w - 12, r.right - w)))}px`;
    kit.style.top = `${Math.round(p.strip.getBoundingClientRect().bottom + 14)}px`;
  };
  const open = (on) => {
    if (kit.hidden === !on) return;
    kit.hidden = !on;
    kitBtn.setAttribute("aria-expanded", on ? "true" : "false");
    if (!on) kitBtn.blur(); // no focus ring stays on a closed panel's button
    if (on) {
      p.drawer.hidden = true;
      saw("loadout");
      dot(kitBtn, false);
      place();
    }
  };
  kitBtn.addEventListener("click", () => open(kit.hidden));
  for (const b of [p.stagesBtn, p.shopBtn, p.backBtn]) b?.addEventListener("click", () => open(false));
  // The stage list hangs under its button (range_mode.js opens it in the same click, after this).
  // The long stages have a group of their own in it, with the cue while it is new
  const hang = () => {
    p.stagesBtn?.setAttribute("aria-expanded", p.drawer.hidden ? "false" : "true");
    if (p.drawer.hidden) return;
    if (p.stagesBtn) p.drawer.style.left = `${Math.round(p.stagesBtn.getBoundingClientRect().left)}px`;
    const first = p.drawer.querySelector('[id^="btn-range-course-"]');
    if (!first || p.drawer.querySelector(".rg-drawer-head")) return;
    const head = make("div", "rg-drawer-head");
    head.innerHTML = glyph("wing");
    head.appendChild(make("b", "", LONG_WORDS.head));
    if (cues.long) head.appendChild(make("i", "rg-cue"));
    head.appendChild(make("small", "", LONG_WORDS.hint));
    first.before(head);
  };
  p.stagesBtn?.addEventListener("click", () => setTimeout(hang, 0));
  p.drawer.addEventListener("click", () => setTimeout(hang, 0));
  // A press outside the panel closes it (a press on the play space comes through closePanels: range_mode.js)
  doc.addEventListener("pointerdown", (ev) => {
    if (!kit.hidden && !kit.contains(ev.target) && !kitBtn.contains(ev.target)) open(false);
  });

  // The stage's name stays whole: its box is never narrower than the name (the goal's line gives way)
  const nameEl = p.stageBox?.querySelector("b");
  let nameWas = null;
  const keepName = () => {
    if (!nameEl || p.stageBox.hidden) return;
    const text = nameEl.textContent;
    if (text === nameWas) return;
    nameWas = text;
    const r = doc.createRange();
    r.selectNodeContents(nameEl);
    const w = Math.ceil(r.getBoundingClientRect().width);
    // The box's own edges count in its width (border-box)
    const cs = doc.defaultView.getComputedStyle(p.stageBox);
    const edge = cs.boxSizing === "border-box" ? ["paddingLeft", "paddingRight", "borderLeftWidth", "borderRightWidth"].reduce((a, k) => a + (parseFloat(cs[k]) || 0), 0) : 0;
    p.stageBox.style.minWidth = w > 0 ? `${Math.ceil(w + 1 + edge)}px` : "";
  };

  const sys = doc.querySelector(".hud-top .action-card");
  let sysW = -1;
  return {
    kitBtn,
    kit,
    closePanels() {
      open(false);
      hang();
      if (p.drawer.hidden && doc.activeElement === p.stagesBtn) p.stagesBtn.blur();
    },
    /** After each change of the bar's state: what shows, the cues, and where the panels hang. */
    sync(info = {}) {
      const has = !p.loadout.hidden || !p.matGroup.hidden;
      matRow.hidden = p.matGroup.hidden;
      if (kitBtn.hidden === has) kitBtn.hidden = !has;
      if (!has) open(false);
      if (info.course) saw("long");
      cues = cuesNow(seen, { hasKit: has, allClear: info.allClear, course: info.course });
      dot(kitBtn, cues.loadout);
      dot(p.stagesBtn, cues.long);
      keepName();
      hang();
      // The strip ends where the page's own marks start
      const w = sys ? Math.round(sys.getBoundingClientRect().width) : 0;
      if (w !== sysW && w > 0) {
        sysW = w;
        doc.body.style.setProperty("--rg-sys-w", `${w}px`);
      }
      if (!kit.hidden) place();
    },
  };
}
