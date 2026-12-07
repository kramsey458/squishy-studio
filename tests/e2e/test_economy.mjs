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
  formatValue,
  parseSaveText,
  popText,
  shortNumber,
} from "../../client/src/economy.js";
import { EVENT_TYPE, REWARD_COMBO_SHIFT, REWARD_FLAG, REWARD_FRESH_SHIFT, REWARD_TIER_SHIFT } from "../../client/src/protocol.js";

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

function rewardEvent({ reasons, combo = 1, fresh = 1, cents = 120, balance = 5000, force = 3400, vec = [12, 4.2, 25], size = 0 }) {
  const a =
    ((reasons & 0x1fff) | (size << REWARD_TIER_SHIFT) | (combo << REWARD_COMBO_SHIFT) | (Math.round(fresh * 255) << REWARD_FRESH_SHIFT)) >>> 0;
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
  assert.equal(REWARD_TIER_SHIFT, pyConst("REWARD_TIER_SHIFT"));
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
  assert.equal(formatMoney(999999), "$9,999");
  assert.equal(formatMoney(123456789), "$1.2M");
  assert.equal(formatMoney(1e16), "$100T");
  assert.equal(shortNumber(1234), "1.2k");
  assert.equal(shortNumber(34000), "34k");
  assert.equal(shortNumber(5.6e6), "5.6M");
  assert.equal(shortNumber(1.2e18), "1.2e18");
  for (let k = 0; k < 30; k++) assert.ok(shortNumber(1.37 * 10 ** k).length <= 6, String(k));
  assert.equal(formatValue(1600, "N"), "1,600 N");
  assert.equal(formatValue(42, "m"), "42 m");
  assert.equal(formatValue(2.5, "m"), "2.5 m");
  assert.equal(formatValue(0.85, "%"), "85%");
  assert.equal(formatValue(3, "bounces"), "3 bounces");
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
  assert.equal(t.main, "+$1.20");
  assert.equal(t.word, "Bump");
  assert.deepEqual(t.tags, ["first time", "combo ×3"]);
  // No unit and no word a new player must guess at (docs/GAME.md §10.7)
  assert.doesNotMatch(`${t.main} ${t.word} ${t.tags.join(" ")}`, /kN|new|record/);
  const big = decodeReward(rewardEvent({ reasons: REWARD_FLAG.HIT | REWARD_FLAG.RECORD, size: 4 }));
  assert.equal(big.size, 4);
  assert.equal(popText(big).word, "Big hit");
  assert.deepEqual(popText(big).tags, ["best ever"]);
  const s = decodeReward(rewardEvent({ reasons: REWARD_FLAG.STRETCH, vec: [1, 0, 0], force: 0 }));
  assert.equal(s.kind, "stretch");
  assert.equal(popText(s).word, "Huge stretch");
  for (const [flag, kind, word] of [
    [REWARD_FLAG.GOAL, "goal", "Goal done"],
    [REWARD_FLAG.STAR | REWARD_FLAG.RECORD, "star", "New star"],
    [REWARD_FLAG.RANK, "rank", "Rank up"],
  ]) {
    const x = decodeReward(rewardEvent({ reasons: flag }));
    assert.equal(x.kind, kind);
    assert.equal(popText(x).word, word);
    assert.deepEqual(popText(x).tags, []);
  }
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
  assert.equal(m.lockedText(6), "Bat costs $60. Hold to swing a bat. You need $47.60 more. Hit Boop to earn it.");
  assert.equal(m.lockedText(100), "Laws lab comes in a later version.");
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

test("the model reads the ramp: next two steps, goals, rank and the record book", () => {
  const m = new EconomyModel();
  m.applyScene({
    ...SCENE_ECON,
    money_cents: 2400,
    ramp: {
      pay_factor: 1.3,
      rank: { rank: 2, push: 170, at: 135.3, next_at: 274.6 },
      next_steps: [
        { type: "upgrade", key: "pay", name: "Bigger pay", price: 30, level: 1 },
        { type: "tool", id: 5, name: "bowling_ball", price: 40 },
      ],
      goals: [
        { slot: "try", family: "toy", text: "Hit Boop with the ball 6 times", have: 2, need: 6 },
        { slot: "run", family: "reach", text: "Farthest flight: reach 25 m", have: 12, need: 25, unit: "m" },
      ],
      goal_prize_cents: 320,
      book: [
        { key: "force_n", label: "Hardest hit", unit: "N", group: "room", best: 1600, stars: 2, of: 8, next: 2000, prev: 1000 },
        { key: "range.distance_m", label: "Farthest flight", unit: "m", group: "range", best: 42, stars: 2, of: null, next: 50, prev: 25 },
      ],
      upgrades: [{ key: "pay", name: "Bigger pay", level: 0, top: null, price: 30, now: "×1" }],
      sizes: [{ at: 0, word: "Bump" }],
    },
  });
  const steps = m.nextSteps();
  assert.equal(steps.length, 2);
  assert.equal(steps[0].label, "Bigger pay (level 1)");
  assert.equal(steps[0].needCents, 600);
  assert.ok(Math.abs(steps[0].frac - 0.8) < 1e-9);
  assert.equal(steps[1].label, "Bowling ball");
  assert.equal(m.nextLine(), "Next: Bigger pay (level 1) $30. Need $6.00 more.");
  const rk = m.rankInfo();
  assert.equal(rk.rank, 2);
  assert.ok(rk.frac > 0.24 && rk.frac < 0.26);
  const goals = m.goals();
  assert.equal(goals[0].progress, "2 of 6");
  assert.equal(goals[1].progress, "12 m of 25 m");
  const book = m.book();
  assert.equal(book[0].bestText, "1,600 N");
  assert.equal(book[0].nextText, "2,000 N");
  assert.ok(Math.abs(book[0].frac - 0.6) < 1e-9);
  assert.equal(book[1].bestText, "42 m");
  assert.equal(m.goalPrizeCents(), 320);
});

test("a balance above the event field adds the amount to the last money", () => {
  const m = new EconomyModel();
  m.applyScene({ ...SCENE_ECON, money_cents: 5_000_000_000 });
  const r = m.applyEvent(rewardEvent({ reasons: REWARD_FLAG.HIT, cents: 250, balance: 0xffffffff }));
  assert.equal(r.balanceSaturated, true);
  assert.equal(m.balanceCents, 5_000_000_250);
});

test("the ramp's throw upgrades reach the slingshot (Faster throws, Quick charge)", async () => {
  const { computeSlingshotLaunch, getSlingshotSpeedRange, SLINGSHOT_SPEEDS } = await import("../../client/src/controls_logic.js");
  const [v0, v1] = SLINGSHOT_SPEEDS[3];
  assert.deepEqual(getSlingshotSpeedRange(3, null), [v0, v1]);
  const [b0, b1] = getSlingshotSpeedRange(3, null, 1.36);
  assert.ok(Math.abs(b0 - v0 * 1.36) < 1e-9 && b1 >= v1 && b1 >= b0);
  assert.ok(getSlingshotSpeedRange(5, { speed_cap: 32, props: [] }, 10)[1] <= 32);
  const base = {
    toolId: 3, pressX: 100, pressY: 300, pressedOnBoop: false,
    startWorld: [-0.6, 0.35, 0.0], camSideStart: [0.0, 0.35, 0.55], aimWorld: [0.0, 0.3, 0.0],
    camRight: [1, 0, 0], camUp: [0, 1, 0], gravity: [0, -9.81, 0],
    roomMin: [-1.2, 0.0, -0.8], roomMax: [1.2, 1.5, 0.8], propRadius: 0.08,
  };
  // A half pull: part charge with no upgrade, full charge with "Quick charge" at half the pull.
  const half = { ...base, curX: 30, curY: 300, maxPullPx: 70 };
  const plain = computeSlingshotLaunch(half);
  const quick = computeSlingshotLaunch({ ...half, pullScale: 0.4 });
  assert.ok(plain.charge < 0.6 && quick.charge === 1);
  const fast = computeSlingshotLaunch({ ...half, speedScale: 1.5 });
  assert.ok(fast.speed > plain.speed);
});
