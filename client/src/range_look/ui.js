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
 * - The page's own sound, settings and help buttons are marks at the right end of the same band.
 *   The volume slider and the frame-rate switch are in Settings (and M and F3 still work).
 * - The pay log's newest line sits in the bar beside the money.
 *
 * No control moves over the play space, and no key changes.
 */

import { rangeCss } from "./ui_css.js";
import { blobArt, glyph, glyphMask } from "./ui_icons.js";

/** The CSS of the bar, the card, the stage list and the loadout panel (range_mode.js puts it in the page). */
export const RANGE_CSS = rangeCss({ sound: glyphMask("sound"), mute: glyphMask("mute"), gear: glyphMask("gear"), help: glyphMask("help") });

/** The words of the loadout panel (plain). */
export const KIT_WORDS = Object.freeze({ button: "Loadout", title: "Loadout", body: "Body" });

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
 * slingBtn, cannonBtn, homeBtn, matGroup, matBtns, matColours, loadout, log, pill}.
 * Returns {sync(), closePanels(), kitBtn, kit}: ``sync`` after each change of the bar's state.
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
      place();
    }
  };
  kitBtn.addEventListener("click", () => open(kit.hidden));
  for (const b of [p.stagesBtn, p.shopBtn, p.backBtn]) b?.addEventListener("click", () => open(false));
  // The stage list hangs under its button (range_mode.js opens it in the same click, after this)
  const hang = () => {
    p.stagesBtn?.setAttribute("aria-expanded", p.drawer.hidden ? "false" : "true");
    if (!p.drawer.hidden && p.stagesBtn) p.drawer.style.left = `${Math.round(p.stagesBtn.getBoundingClientRect().left)}px`;
  };
  p.stagesBtn?.addEventListener("click", () => setTimeout(hang, 0));
  p.drawer.addEventListener("click", () => setTimeout(hang, 0));
  // A press outside the panel closes it (a press on the play space comes through closePanels: range_mode.js)
  doc.addEventListener("pointerdown", (ev) => {
    if (!kit.hidden && !kit.contains(ev.target) && !kitBtn.contains(ev.target)) open(false);
  });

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
    /** After each change of the bar's state: what shows, and where the panels hang. */
    sync() {
      const has = !p.loadout.hidden || !p.matGroup.hidden;
      matRow.hidden = p.matGroup.hidden;
      if (kitBtn.hidden === has) kitBtn.hidden = !has;
      if (!has) open(false);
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
