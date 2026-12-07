// The force economy, client side: a pure view model with no DOM (docs/GAME.md).
//
// The server owns the money (SCENE.economy and the `reward` event, PROTOCOL.md
// §6). This module only reads, formats and stores what the server sent:
// reward events become pop texts, SCENE.economy becomes the money line, the
// next thing to buy, the records line, the ways found and the challenges.
// The save blob is kept in localStorage and can go out and come in as text.

import { EVENT_TYPE, REWARD_COMBO_SHIFT, REWARD_FLAG, REWARD_FRESH_SHIFT } from "./protocol.js";

export const SAVE_STORAGE_KEY = "squishy_economy_v1";
export const SAVE_BACKUP_KEY = "squishy_economy_v1_backup";
export const EXPORT_PREFIX = "SQUISHY-SAVE-1 ";
export const SAVE_FORMAT = "squishy-economy";

/** Names for the shop and the tool bar. A tool missing here shows its id name. */
export const ITEM_NAMES = Object.freeze({
  grab: "Grab",
  poke: "Poke",
  pin: "Nail",
  ball: "Ball",
  crate: "Crate",
  bowling_ball: "Bowling ball",
  bat: "Bat",
  gravity_flip: "Flip gravity",
  zero_g: "Zero gravity",
  slow_motion: "Slow motion",
  fan: "Fan",
  vortex: "Vortex",
  freeze_ray: "Freeze ray",
  soften_ray: "Soften ray",
  sticky: "Sticky",
  blade: "Blade",
  shockwave: "Pulse",
  heal: "Heal",
  second_body: "Second buddy",
  law_lab: "Laws lab",
});

export function itemName(name) {
  return ITEM_NAMES[name] || String(name || "").replace(/_/g, " ");
}

// ---------------------------------------------------------------------------
// Formatting (real units)
// ---------------------------------------------------------------------------

/** @param {number} cents */
export function formatMoney(cents, currency = "$") {
  const c = Math.max(0, Math.round(Number(cents) || 0));
  const dollars = c / 100;
  if (dollars >= 1000) {
    return `${currency}${Math.floor(dollars).toLocaleString("en-US")}`;
  }
  return `${currency}${dollars.toFixed(2)}`;
}

/** Whole dollars, for prices. */
export function formatPrice(dollars, currency = "$") {
  return `${currency}${Math.round(Number(dollars) || 0).toLocaleString("en-US")}`;
}

/** @param {number} n newtons */
export function formatForce(n) {
  const v = Math.max(0, Number(n) || 0);
  if (v < 1000) return `${Math.round(v)} N`;
  if (v < 10000) return `${(v / 1000).toFixed(1)} kN`;
  if (v < 1e6) return `${Math.round(v / 1000)} kN`;
  return `${(v / 1e6).toFixed(1)} MN`;
}

export function formatImpulse(ns) {
  const v = Math.max(0, Number(ns) || 0);
  return v < 10 ? `${v.toFixed(1)} N·s` : `${Math.round(v)} N·s`;
}

export function formatSpeed(ms) {
  return `${Math.max(0, Number(ms) || 0).toFixed(1)} m/s`;
}

export function formatSeconds(s) {
  return `${Math.max(0, Number(s) || 0).toFixed(1)} s`;
}

/** One record value in its unit: force_n 4422 -> "4.4 kN". */
export function formatRecord(key, value) {
  switch (key) {
    case "force_n":
      return formatForce(value);
    case "impulse_ns":
    case "impulse_3s":
      return formatImpulse(value);
    case "speed_ms":
      return formatSpeed(value);
    case "air_s":
    case "flight_s":
      return formatSeconds(value);
    case "combo":
    case "juggle":
      return `${Math.round(Number(value) || 0)} hits`;
    case "stretch":
      return `${Math.round((Number(value) || 0) * 100)}%`;
    default:
      return `${Math.round((Number(value) || 0) * 100) / 100}`;
  }
}

export const RECORD_LABELS = Object.freeze({
  force_n: "Hardest hit",
  impulse_ns: "Biggest push",
  speed_ms: "Fastest hit",
  air_s: "Air before a hit",
  combo: "Longest combo",
  juggle: "Hits before landing",
  stretch: "Biggest stretch",
  impulse_3s: "Most in 3 s",
  flight_s: "Longest flight",
});

// ---------------------------------------------------------------------------
// The reward event (type 12)
// ---------------------------------------------------------------------------

/**
 * Decode a reward event record (PROTOCOL.md §6.1).
 * @param {{type:number, body:number, a:number, b:number, pos:number[], vec:number[], magnitude:number, param:number}} ev
 */
export function decodeReward(ev) {
  const a = ev.a >>> 0;
  const reasons = a & 0xffff;
  let kind = "hit";
  if (reasons & REWARD_FLAG.PUSH) kind = "push";
  else if (reasons & REWARD_FLAG.STRETCH) kind = "stretch";
  else if (reasons & REWARD_FLAG.TEAR) kind = "tear";
  else if (!(reasons & REWARD_FLAG.HIT) && reasons & REWARD_FLAG.AIR) kind = "flight";
  const vec = ev.vec || [0, 0, 0];
  const out = {
    kind,
    body: ev.body,
    reasons,
    amountCents: Math.round((Number(ev.magnitude) || 0) * 100),
    balanceCents: ev.b >>> 0,
    combo: (a >>> REWARD_COMBO_SHIFT) & 0xff,
    fresh: ((a >>> REWARD_FRESH_SHIFT) & 0xff) / 255,
    force: Number(ev.param) || 0,
    pos: ev.pos ? [ev.pos[0], ev.pos[1], ev.pos[2]] : [0, 0, 0],
    impulse: 0,
    speed: 0,
    energy: 0,
    stretch: 0,
    area: 0,
    isNew: Boolean(reasons & REWARD_FLAG.NEW_WAY),
    isRecord: Boolean(reasons & REWARD_FLAG.RECORD),
    tired: Boolean(reasons & REWARD_FLAG.TIRED),
    idle: Boolean(reasons & REWARD_FLAG.IDLE),
  };
  if (kind === "stretch") {
    out.stretch = vec[0];
    out.energy = vec[2];
  } else if (kind === "tear") {
    out.area = vec[0];
  } else {
    out.impulse = vec[0];
    out.speed = vec[1];
    out.energy = vec[2];
  }
  return out;
}

/**
 * The text of a pop at the impact point: "+$1.20 · 3.4 kN" and its tags.
 * @param {ReturnType<typeof decodeReward>} r
 */
export function popText(r, currency = "$") {
  let main = `+${formatMoney(r.amountCents, currency)}`;
  if (r.kind === "hit" || r.kind === "push") {
    if (r.force > 0) main += ` · ${formatForce(r.force)}`;
  } else if (r.kind === "stretch") {
    main += ` · stretch ${Math.round(r.stretch * 100)}%`;
  } else if (r.kind === "tear") {
    main += ` · tear ${(r.area * 1e4).toFixed(1)} cm²`;
  }
  const tags = [];
  if (r.isNew) tags.push("new");
  if (r.isRecord) tags.push("record");
  if (r.reasons & REWARD_FLAG.COMBO && r.combo >= 2) tags.push(`×${r.combo}`);
  if (r.reasons & REWARD_FLAG.AIR) tags.push("air");
  if (r.idle) tags.push("idle");
  else if (r.tired) tags.push("again");
  return { main, tags };
}

// ---------------------------------------------------------------------------
// Save as text (export and import)
// ---------------------------------------------------------------------------

function utf8ToBase64(text) {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}

function base64ToUtf8(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

/** @param {Record<string, unknown>} blob */
export function exportSaveText(blob) {
  return EXPORT_PREFIX + utf8ToBase64(JSON.stringify(blob));
}

/**
 * Read a save from text: the export form or plain JSON. Throws on bad text.
 * @param {string} text
 */
export function parseSaveText(text) {
  const t = String(text || "").trim();
  if (!t) throw new Error("The text is empty.");
  let json = t;
  if (t.startsWith(EXPORT_PREFIX.trim())) {
    const b64 = t.slice(EXPORT_PREFIX.trim().length).replace(/\s+/g, "");
    try {
      json = base64ToUtf8(b64);
    } catch {
      throw new Error("The save text is damaged.");
    }
  }
  let blob;
  try {
    blob = JSON.parse(json);
  } catch {
    throw new Error("This is not a save.");
  }
  if (!blob || typeof blob !== "object" || Array.isArray(blob)) throw new Error("This is not a save.");
  if (blob.format !== undefined && blob.format !== SAVE_FORMAT) throw new Error("This is not a save of this game.");
  return blob;
}

// ---------------------------------------------------------------------------
// Persistence rules
// ---------------------------------------------------------------------------

function readJson(storage, key) {
  try {
    const raw = storage?.getItem(key);
    if (!raw) return null;
    const v = JSON.parse(raw);
    return v && typeof v === "object" && !Array.isArray(v) ? v : null;
  } catch {
    return null;
  }
}

function writeJson(storage, key, value) {
  try {
    storage?.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

/**
 * When to send the stored save and when to write the server's save back.
 *
 * - On each HELLO with a stored save: send `restore_economy` once and write
 *   nothing until its reply came. Then write each SCENE's save.
 * - With no stored save: write from the first SCENE on.
 * - A write that would lower the money earned keeps the old save in a backup
 *   key first, so a lost restore never loses progress.
 * - The field `buddy` (Boop's own state, for the mind) belongs to the client:
 *   the stored copy wins over the server's copy.
 */
export class SavePolicy {
  constructor(storage) {
    this.storage = storage;
    this.waitingForRestore = false;
    this.buddy = undefined;
  }

  stored() {
    return readJson(this.storage, SAVE_STORAGE_KEY);
  }

  backup() {
    return readJson(this.storage, SAVE_BACKUP_KEY);
  }

  /** @returns {Record<string, unknown> | null} the restore command to send, if any */
  onHello() {
    const blob = this.stored();
    if (blob && typeof blob.buddy === "object" && this.buddy === undefined) this.buddy = blob.buddy;
    if (!blob) {
      this.waitingForRestore = false;
      return null;
    }
    this.waitingForRestore = true;
    return { cmd: "restore_economy", save: blob };
  }

  onRestoreReply() {
    this.waitingForRestore = false;
  }

  /** Set Boop's own state (the mind hook). It is written with the next save. */
  setBuddy(obj) {
    this.buddy = obj;
    const cur = this.stored();
    if (cur) writeJson(this.storage, SAVE_STORAGE_KEY, { ...cur, buddy: obj });
  }

  /**
   * Write the server's save. Returns true when it was written.
   * @param {Record<string, unknown> | null | undefined} serverSave
   */
  onSave(serverSave) {
    if (!serverSave || typeof serverSave !== "object" || this.waitingForRestore) return false;
    const next = { ...serverSave };
    if (this.buddy !== undefined) next.buddy = this.buddy;
    const cur = this.stored();
    if (cur && Number(next.earned_cents || 0) < Number(cur.earned_cents || 0)) {
      writeJson(this.storage, SAVE_BACKUP_KEY, cur);
    }
    return writeJson(this.storage, SAVE_STORAGE_KEY, next);
  }
}

// ---------------------------------------------------------------------------
// The view model
// ---------------------------------------------------------------------------

export class EconomyModel {
  constructor() {
    /** @type {any} */
    this.data = null;
    this.balanceCents = 0;
    this.lastReward = null;
  }

  get active() {
    return Boolean(this.data && this.data.active);
  }

  get currency() {
    return (this.data && this.data.currency) || "$";
  }

  /** @param {any} econ SCENE.economy */
  applyScene(econ) {
    if (!econ || typeof econ !== "object") return false;
    this.data = econ;
    this.balanceCents = Math.max(0, Number(econ.money_cents) || 0);
    return true;
  }

  /** @param {any} ev a protocol event; returns the decoded reward or null */
  applyEvent(ev) {
    if (!ev || ev.type !== EVENT_TYPE.REWARD) return null;
    const r = decodeReward(ev);
    this.balanceCents = r.balanceCents;
    this.lastReward = r;
    return r;
  }

  shop() {
    return Array.isArray(this.data?.shop) ? this.data.shop : [];
  }

  item(id) {
    return this.shop().find((it) => it.id === id) || null;
  }

  /** The next thing to buy, its price and what is missing. */
  next() {
    const id = this.data?.next;
    if (id === null || id === undefined) return null;
    const it = this.item(id);
    if (!it) return null;
    const priceCents = Math.round(Number(it.price) * 100);
    return { item: it, priceCents, needCents: Math.max(0, priceCents - this.balanceCents), affordable: this.balanceCents >= priceCents };
  }

  /** The top prize: the dearest entry. */
  topPrize() {
    let best = null;
    for (const it of this.shop()) if (!best || it.price > best.price) best = it;
    return best;
  }

  nextLine() {
    if (!this.data) return "";
    if (!this.active) return "Sandbox: free play. Money is off.";
    const n = this.next();
    const c = this.currency;
    if (!n) {
      const top = this.topPrize();
      if (top && !top.owned && top.available === false) {
        return `All bought. Top prize: ${itemName(top.name)} ${formatPrice(top.price, c)}, coming later.`;
      }
      return "All bought. Records and challenges still count.";
    }
    const name = itemName(n.item.name);
    if (n.affordable) return `Next: ${name} ${formatPrice(n.item.price, c)}. Tap it to buy.`;
    return `Next: ${name} ${formatPrice(n.item.price, c)}. Need ${formatMoney(n.needCents, c)} more.`;
  }

  /** What a locked tool button says: price, hint, and what is missing. */
  lockedText(id) {
    const it = this.item(id);
    if (!it) return "";
    const c = this.currency;
    const price = formatPrice(it.price, c);
    const need = Math.max(0, Math.round(it.price * 100) - this.balanceCents);
    const tail = need > 0 ? `Need ${formatMoney(need, c)} more.` : "Tap again to buy.";
    return `${itemName(it.name)}, ${price}. ${it.hint || ""} ${tail}`.replace(/\s+/g, " ").trim();
  }

  records() {
    const recs = this.data?.records || {};
    const out = [];
    for (const key of Object.keys(RECORD_LABELS)) {
      if (recs[key] === undefined) continue;
      out.push({ key, label: RECORD_LABELS[key], value: recs[key], text: formatRecord(key, recs[key]) });
    }
    return out;
  }

  recordsLine(max = 3) {
    const recs = this.records();
    if (!recs.length) return "";
    const pick = ["force_n", "speed_ms", "combo", "flight_s", "impulse_ns"];
    const parts = [];
    for (const k of pick) {
      const r = recs.find((x) => x.key === k);
      if (r) parts.push(k === "combo" ? `combo ${Math.round(r.value)}` : r.text);
      if (parts.length >= max) break;
    }
    return parts.length ? `Best: ${parts.join(" · ")}` : "";
  }

  discoveries() {
    const d = this.data?.discoveries || {};
    return { found: Array.isArray(d.found) ? d.found : [], total: Number(d.total) || 0 };
  }

  challenges() {
    return Array.isArray(this.data?.challenges) ? this.data.challenges : [];
  }

  progressLine() {
    const d = this.discoveries();
    const ch = this.challenges();
    const done = ch.filter((c) => c.done).length;
    return `Ways ${d.found.length}/${d.total} · Challenges ${done}/${ch.length}`;
  }

  saveBlob() {
    return this.data?.save || null;
  }
}
