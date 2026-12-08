/**
 * The Range's look: the player's control in the page's Settings panel. One group, "Range Graphics",
 * with Auto, Low, Medium and High. It uses the panel's own classes, so it looks as the other
 * groups do. The look adds it to the panel (the page's markup does not change).
 */

import { CHOICES } from "./quality.js";

const LABEL = { auto: "Auto", low: "Low", medium: "Medium", high: "High", soft: "Low (no graphics card)" };

/** Add the group to the Settings panel. ``quality``: the look's LookQuality. */
export function mountLookSetting(quality) {
  if (typeof document === "undefined") return null;
  const panel = document.getElementById("settings-panel");
  if (!panel || document.getElementById("set-look-group")) return null;
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  };
  const group = el("div", "setting-group");
  group.id = "set-look-group";
  const row = el("div", "setting-label-row");
  const value = el("span", "setting-value");
  value.id = "set-look-val";
  row.append(el("span", "setting-label", "Range Graphics"), value);
  const bar = el("div", "settings-preset-bar");
  const buttons = CHOICES.map((c) => {
    const b = el("button", "preset-btn", LABEL[c]);
    b.type = "button";
    b.id = `set-look-${c}`;
    b.dataset.look = c;
    b.addEventListener("click", () => quality.choose(c));
    bar.append(b);
    return b;
  });
  const note = el("div", "setting-help-note", "Auto measures this computer when the Range opens and picks a level.");
  group.append(row, bar, note);
  const first = panel.querySelector(".setting-group");
  if (first) first.insertAdjacentElement("afterend", group);
  else panel.append(group);
  const refresh = () => {
    for (const b of buttons) b.classList.toggle("active", b.dataset.look === quality.choice);
    value.textContent = quality.choice === "auto" ? `Auto: ${LABEL[quality.name]}` : LABEL[quality.name];
  };
  quality.onChange = refresh;
  refresh();
  return { group, refresh };
}
