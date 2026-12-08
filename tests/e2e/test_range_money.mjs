// Tests of the Range's money parts (client/src/range_money.js): the pure parts only.
import test from "node:test";
import assert from "node:assert/strict";

import {
  LOG,
  MAX_WALLET_CENTS,
  MOTES,
  addToLog,
  createWallet,
  formatForce,
  formatMoney,
  logLineText,
  moteCount,
  rollValue,
  usualPay,
  walletFromJSON,
} from "../../client/src/range_money.js";

test("money and force read as plain words", () => {
  assert.equal(formatMoney(42), "$0.42");
  assert.equal(formatMoney(123400), "$1,234");
  assert.equal(formatMoney(1_250_000), "$13k");
  assert.equal(formatMoney(-5), "$0");
  assert.equal(formatMoney(Number.NaN), "$0");
  // A whole amount has no cents: one form on the bar, the card and in the Shop
  assert.equal(formatMoney(6500), "$65");
  assert.equal(formatMoney(1240), "$12.40");
  assert.equal(formatMoney(95000), "$950");
  assert.equal(formatForce(840), "840 N");
  assert.equal(formatForce(3400), "3.4 kN");
  assert.equal(formatForce(1.2e6), "1.2 MN");
});

test("the wallet never goes negative, never holds NaN and refuses a spend it cannot pay", () => {
  const w = createWallet({ cents: 500 });
  assert.equal(w.cents, 500);
  w.add(250);
  assert.equal(w.cents, 750);
  assert.equal(w.earnedCents, 250);
  assert.equal(w.spend(1000), false);
  assert.equal(w.cents, 750);
  assert.equal(w.spend(700), true);
  assert.equal(w.cents, 50);
  assert.equal(w.spentCents, 700);
  w.add(Number.NaN);
  w.add(-30);
  assert.equal(w.cents, 50);
  w.set(MAX_WALLET_CENTS * 10);
  assert.equal(w.cents, MAX_WALLET_CENTS);
  assert.equal(w.canAfford(MAX_WALLET_CENTS), true);
});

test("a wallet save loads back, and a broken or foreign save gives an empty wallet with no error", () => {
  const w = createWallet({ cents: 1234 });
  const back = walletFromJSON(JSON.parse(JSON.stringify(w)));
  assert.equal(back.cents, 1234);
  assert.equal(walletFromJSON(null).cents, 0);
  assert.equal(walletFromJSON("x").cents, 0);
  // The old room save (format "squishy-economy") is not a Range wallet: it loads as empty.
  assert.equal(walletFromJSON({ format: "squishy-economy", version: 1, money_cents: 9000 }).cents, 0);
  assert.equal(walletFromJSON({ format: "squishy-range-wallet", version: 99, cents: 77 }).cents, 77);
});

test("motes: none for a small pay, one for a usual pay, more for each doubling, never more than the cap", () => {
  assert.equal(moteCount(0, 100), 0);
  assert.equal(moteCount(20, 100), 0);
  assert.equal(moteCount(60, 100), 1);
  assert.equal(moteCount(100, 100), 2);
  assert.equal(moteCount(400, 100), 4);
  assert.equal(moteCount(1e9, 100), MOTES.maxPerPay);
  // The usual pay moves slowly toward the pays
  let u = 0;
  u = usualPay(u, 100);
  assert.equal(u, 100);
  u = usualPay(u, 1000);
  assert.ok(u > 100 && u < 200);
});

test("the pill counts up with an ease-out and shows a fall at once", () => {
  assert.equal(rollValue(0, 1000, 0, 0), 0);
  const mid = rollValue(0, 1000, 0, 325);
  assert.ok(mid > 500 && mid < 1000, `mid ${mid}`);
  assert.equal(rollValue(0, 1000, 0, 650), 1000);
  assert.equal(rollValue(0, 1000, 0, 5000), 1000);
  assert.equal(rollValue(1000, 200, 0, 1), 200);
});

test("the side log merges acts of one group close together, and keeps the others apart", () => {
  const log = [];
  addToLog(log, { cents: 120, group: "hit", many: "hits", forceN: 3400, word: "Hard hit" }, 0);
  addToLog(log, { cents: 100, group: "hit", many: "hits", forceN: 5000 }, 500);
  addToLog(log, { cents: 120, group: "hit", many: "hits", forceN: 1000 }, 1200);
  assert.equal(log.length, 1);
  assert.equal(logLineText(log[0]), "+$3.40 · 3 hits · up to 5.0 kN");
  addToLog(log, { cents: 500, word: "Wall 2" }, 1300);
  addToLog(log, { cents: 500, word: "Wall 3" }, 1400);
  assert.equal(log.length, 3);
  assert.equal(logLineText(log[0]), "+$5 · Wall 3");
  addToLog(log, { cents: 50, group: "hit", forceN: 900, word: "Hit" }, 1400 + LOG.mergeMs + 1);
  assert.equal(log.length, 4);
  assert.equal(logLineText(log[0]), "+$0.50 · 900 N · Hit");
  addToLog(log, { cents: 0, group: "hit" }, 9000);
  assert.equal(log.length, 4);
  for (let i = 0; i < LOG.keep + 10; i++) addToLog(log, { cents: 1, word: `w${i}` }, 10000 + i);
  assert.equal(log.length, LOG.keep);
});
