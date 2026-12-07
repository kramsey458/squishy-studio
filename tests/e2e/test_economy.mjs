// Node tests of the force economy view model (client/src/economy.js) and of
// the protocol additions (client/src/protocol.js, PROTOCOL.md §6).
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  EXPORT_PREFIX,
  EconomyModel,
  SAVE_BACKUP_KEY,
  SAVE_STORAGE_KEY,
  SavePolicy,
  decodeReward,
  exportSaveText,
  formatForce,
  formatMoney,
  formatRecord,
  parseSaveText,
  popText,
} from "../../client/src/economy.js";
import { EVENT_TYPE, REWARD_COMBO_SHIFT, REWARD_FLAG, REWARD_FRESH_SHIFT } from "../../client/src/protocol.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PY_PROTOCOL = fs.readFileSync(path.join(__dirname, "..", "..", "server", "protocol.py"), "utf8");

function pyConst(name) {
  const m = PY_PROTOCOL.match(new RegExp(`^${name}\\s*=\\s*(.+?)\\s*(#.*)?$`, "m"));
  assert.ok(m, `missing ${name} in server/protocol.py`);
  const expr = m[1].trim();
  const shift = expr.match(/^1\s*<<\s*(\d+)$/);
  return shift ? 1 << Number(shift[1]) : Number(expr);
}

class MemoryStorage {
  constructor() {
    this.map = new Map();
  }
  getItem(k) {
    return this.map.has(k) ? this.map.get(k) : null;
  }
  setItem(k, v) {
    this.map.set(k, String(v));
  }
}

function rewardEvent({ reasons, combo = 1, fresh = 1, cents = 120, balance = 5000, force = 3400, vec = [12, 4.2, 25] }) {
  const a = ((reasons & 0xffff) | (combo << REWARD_COMBO_SHIFT) | (Math.round(fresh * 255) << REWARD_FRESH_SHIFT)) >>> 0;
  return { type: EVENT_TYPE.REWARD, body: 0, a, b: balance, pos: [0.1, 0.6, 0], vec, magnitude: cents / 100, param: force };
}

const SCENE_ECON = {
  version: 1,
  active: true,
  currency: "$",
  money_cents: 1240,
  earned_cents: 1240,
  next: 5,
  shop: [
    { id: 0, name: "grab", price: 0, owned: true, available: true, hint: "Drag Boop anywhere." },
    { id: 5, name: "bowling_ball", price: 40, owned: false, available: true, hint: "Throw a heavy bowling ball." },
    { id: 6, name: "bat", price: 60, owned: false, available: true, hint: "Hold to swing a bat." },
    { id: 100, name: "law_lab", price: 1500, owned: false, available: false, hint: "Set the laws of physics by hand." },
  ],
  records: { force_n: 4422.6, speed_ms: 11.4, combo: 4 },
  discoveries: { found: [{ key: "hit:wall:head", name: "Head vs a wall" }], total: 120 },
  challenges: [
    { key: "feat:force_2k", name: "A hit over 2 kN", done: true },
    { key: "feat:flight_2", name: "Keep Boop off the ground for 2 s", done: false },
  ],
  save: { format: "squishy-economy", v: 1, money_cents: 1240, earned_cents: 1240, owned: [] },
};

test("protocol.js reward constants match server/protocol.py", () => {
  assert.equal(EVENT_TYPE.REWARD, pyConst("EV_REWARD"));
  assert.equal(REWARD_COMBO_SHIFT, pyConst("REWARD_COMBO_SHIFT"));
  assert.equal(REWARD_FRESH_SHIFT, pyConst("REWARD_FRESH_SHIFT"));
  for (const [k, v] of Object.entries(REWARD_FLAG)) {
    const pyName = k === "NEW_WAY" ? "REWARD_NEW_WAY" : `REWARD_${k}`;
    assert.equal(v, pyConst(pyName), k);
  }
});

test("money and force use real units", () => {
  assert.equal(formatMoney(0), "$0.00");
  assert.equal(formatMoney(1240), "$12.40");
  assert.equal(formatMoney(123456789), "$1,234,567");
  assert.equal(formatForce(340), "340 N");
  assert.equal(formatForce(3400), "3.4 kN");
  assert.equal(formatForce(52000), "52 kN");
  assert.equal(formatRecord("speed_ms", 11.43), "11.4 m/s");
  assert.equal(formatRecord("impulse_3s", 227.4), "227 N·s");
  assert.equal(formatRecord("stretch", 1), "100%");
  assert.equal(formatRecord("combo", 4), "4 hits");
});

test("a reward event decodes with its flags, combo, freshness and balance", () => {
  const ev = rewardEvent({ reasons: REWARD_FLAG.HIT | REWARD_FLAG.NEW_WAY | REWARD_FLAG.COMBO, combo: 3, fresh: 0.5 });
  const r = decodeReward(ev);
  assert.equal(r.kind, "hit");
  assert.equal(r.amountCents, 120);
  assert.equal(r.balanceCents, 5000);
  assert.equal(r.combo, 3);
  assert.ok(Math.abs(r.fresh - 0.5) < 0.01);
  assert.equal(r.isNew, true);
  assert.equal(r.impulse, 12);
  assert.equal(r.speed, 4.2);
  const t = popText(r);
  assert.equal(t.main, "+$1.20 · 3.4 kN");
  assert.deepEqual(t.tags, ["new", "×3"]);
  const s = decodeReward(rewardEvent({ reasons: REWARD_FLAG.STRETCH, vec: [1, 0, 0], force: 0 }));
  assert.equal(s.kind, "stretch");
  assert.equal(popText(s).main, "+$1.20 · stretch 100%");
  const f = decodeReward(rewardEvent({ reasons: REWARD_FLAG.AIR | REWARD_FLAG.RECORD, force: 0 }));
  assert.equal(f.kind, "flight");
  // The top bit of a (freshness 255) must not make the value negative.
  const full = decodeReward(rewardEvent({ reasons: REWARD_FLAG.PUSH, fresh: 1 }));
  assert.equal(full.fresh, 1);
  assert.equal(full.kind, "push");
});

test("the model shows the next thing to buy, what is missing, and the top prize", () => {
  const m = new EconomyModel();
  assert.equal(m.applyScene(SCENE_ECON), true);
  assert.equal(m.nextLine(), "Next: Bowling ball $40. Need $27.60 more.");
  assert.match(m.lockedText(6), /^Bat, \$60\. Hold to swing a bat\. Need \$47\.60 more\.$/);
  assert.equal(m.recordsLine(), "Best: 4.4 kN · 11.4 m/s · combo 4");
  assert.equal(m.progressLine(), "Ways 1/120 · Challenges 1/2");
  m.applyEvent(rewardEvent({ reasons: REWARD_FLAG.HIT, balance: 4100 }));
  assert.equal(m.balanceCents, 4100);
  assert.equal(m.nextLine(), "Next: Bowling ball $40. Tap it to buy.");
  m.applyScene({ ...SCENE_ECON, next: null, shop: SCENE_ECON.shop.map((it) => ({ ...it, owned: it.available })) });
  assert.equal(m.nextLine(), "All bought. Top prize: Laws lab $1,500, coming later.");
  m.applyScene({ ...SCENE_ECON, active: false });
  assert.equal(m.nextLine(), "Sandbox: free play. Money is off.");
  assert.equal(m.applyEvent({ type: EVENT_TYPE.IMPACT }), null);
  assert.equal(m.applyScene(undefined), false);
});

test("a save goes out as text and comes back, also as plain JSON", () => {
  const blob = { format: "squishy-economy", v: 1, money_cents: 4250, buddy: { name: "Boöp ★" }, future: [1, 2] };
  const text = exportSaveText(blob);
  assert.ok(text.startsWith(EXPORT_PREFIX));
  assert.deepEqual(parseSaveText(text), blob);
  assert.deepEqual(parseSaveText(`  ${text.replace(EXPORT_PREFIX, EXPORT_PREFIX + "\n")}  `), blob);
  assert.deepEqual(parseSaveText(JSON.stringify(blob)), blob);
  assert.throws(() => parseSaveText(""), /empty/);
  assert.throws(() => parseSaveText("hello"), /not a save/);
  assert.throws(() => parseSaveText("[1,2]"), /not a save/);
  assert.throws(() => parseSaveText('{"format":"other"}'), /not a save of this game/);
  assert.throws(() => parseSaveText(EXPORT_PREFIX + "%%%"), /damaged/);
});

test("the save policy restores first, never writes over a save before the restore, and keeps a backup", () => {
  const storage = new MemoryStorage();
  const p = new SavePolicy(storage);
  // No stored save: nothing to restore, write at once.
  assert.equal(p.onHello(), null);
  assert.equal(p.onSave({ money_cents: 100, earned_cents: 100 }), true);
  // A stored save: send it, write nothing until the reply.
  const q = new SavePolicy(storage);
  const cmd = q.onHello();
  assert.deepEqual(cmd, { cmd: "restore_economy", save: { money_cents: 100, earned_cents: 100 } });
  assert.equal(q.onSave({ money_cents: 0, earned_cents: 0 }), false);
  assert.equal(JSON.parse(storage.getItem(SAVE_STORAGE_KEY)).earned_cents, 100);
  q.onRestoreReply();
  // A save that earned less (the restore failed) keeps the old one as a backup.
  assert.equal(q.onSave({ money_cents: 5, earned_cents: 5 }), true);
  assert.equal(JSON.parse(storage.getItem(SAVE_BACKUP_KEY)).earned_cents, 100);
  assert.equal(q.backup().earned_cents, 100);
  // Boop's own state belongs to the client and stays in the save.
  q.setBuddy({ mood: 0.8 });
  q.onSave({ money_cents: 6, earned_cents: 6, buddy: { mood: 0.1 } });
  assert.deepEqual(JSON.parse(storage.getItem(SAVE_STORAGE_KEY)).buddy, { mood: 0.8 });
  // Broken storage never throws.
  const broken = new SavePolicy({
    getItem() {
      throw new Error("blocked");
    },
    setItem() {
      throw new Error("blocked");
    },
  });
  assert.equal(broken.onHello(), null);
  assert.equal(broken.onSave({ earned_cents: 1 }), false);
});

test("client modules that switch on event types ignore the new reward type", () => {
  const src = path.join(__dirname, "..", "..", "client", "src");
  const audio = fs.readFileSync(path.join(src, "audio.js"), "utf8");
  assert.match(audio, /default:/);
  // main.js mounts the economy HUD once, after its own event handler.
  const main = fs.readFileSync(path.join(src, "main.js"), "utf8");
  const mount = main.indexOf("mountEconomyHud({");
  assert.ok(mount > main.indexOf("state.onEvent = "), "mount after state.onEvent");
  assert.ok(mount < main.indexOf("connection.connect()"), "mount before connect");
});
