// The toy box's rules in the page (client/src/toybox_logic.js): where a toy may stand, the snap
// of the ghost, the tray's model and the pick of a placed toy. The server owns the same rules
// (server/toybox.py, tests/server/test_toybox.py): the numbers here are stage 1's.
import test from "node:test";
import assert from "node:assert/strict";

import { HANDLE, PIECE_UI, buildSaveFromScene, handlePoints, parseSave } from "../../client/src/room_build_logic.js";
import {
  ROOM_FAN_TILT,
  TOY_FALLBACK,
  roomToyAt,
  roomToyHalf,
  roomToyLeft,
  roomToySpec,
  toyAt,
  toyFits,
  toyLeft,
  toySpot,
  toySpots,
  trayModel,
} from "../../client/src/toybox_logic.js";
import { toyShape } from "../../client/src/toybox_view.js";

const BOX = TOY_FALLBACK;
// HELLO.range.toybox as the server sends it (server/toybox.py hello_json), with the room numbers
const HELLO = {
  ...TOY_FALLBACK,
  room_scale: 0.5,
  toys: {
    fan: { ...TOY_FALLBACK.toys.fan, room: { kind: "fan", size: 1.4, power: 0.45 } },
    pad: { ...TOY_FALLBACK.toys.pad, room: { kind: "pad", length: 0.65, power: 1.6 } },
    mattress: { ...TOY_FALLBACK.toys.mattress, room: { kind: "foam", length: 1.2, size: 0.5, soft: 0.26 } },
  },
};
// Stage 1 (server/toybox.py build_rules("s1")): the launcher, the door and the foam
const S1 = { slots: 2, no_place: [[-3, 1.6], [7.65, 8.35], [12.25, 12.95]], x_min: 1.6, x_max: 11.4, pieces: [], pack: [], owned: { fan: 2, pad: 2, mattress: 2 } };

test("a toy stands on the course, out of each no-place span and of the other toys", () => {
  assert.equal(toyFits(BOX, S1, "fan", 4.0), true);
  assert.equal(toyFits(BOX, S1, "fan", 8.0), false); // the door
  assert.equal(toyFits(BOX, S1, "fan", 1.0), false); // the launcher
  assert.equal(toyFits(BOX, S1, "mattress", 11.0), false); // past the end
  assert.equal(toyFits(BOX, S1, "pad", 4.0, [{ toy: "fan", x: 4.5 }]), false);
  assert.equal(toyFits(BOX, S1, "pad", 6.5, [{ toy: "fan", x: 4.0 }]), true);
  assert.equal(toyFits(BOX, S1, "rocket", 4.0), false);
  assert.equal(toyFits(BOX, null, "fan", 4.0), false);
});

test("the ghost snaps to the nearest floor where the toy fits, else it shows red at the pointer", () => {
  const near = toySpot(BOX, S1, "pad", 7.3); // the pad's end in the door's span: it slides back
  assert.equal(near.ok, true);
  assert.ok(near.x <= 7.65 - 0.62 + 1e-6 && near.x > 6.4);
  const bad = toySpot(BOX, S1, "fan", 8.0);
  assert.equal(bad.ok, false);
  assert.equal(bad.x, 8.0);
  const mm = toySpot(BOX, S1, "fan", 4.12345);
  assert.equal(mm.x, 4.123); // the millimetre, as the server keeps it
});

test("the tray counts each toy and the free spots", () => {
  const build = { ...S1, pieces: [{ id: 1, toy: "fan", x: 4 }] };
  assert.equal(toyLeft(BOX, build, "fan"), 1);
  const m = trayModel(BOX, build);
  assert.equal(m.used, 1);
  assert.equal(m.free, 1);
  // The spring, the balloons and the rocket: the free set's counts (one spring, no body toy)
  assert.deepEqual(
    m.tiles.map((t) => [t.key, t.left, t.ok, t.shop]),
    [
      ["fan", 1, true, false],
      ["pad", 2, true, false],
      ["mattress", 2, true, false],
      ["spring", 1, true, false],
      ["balloons", 0, false, true],
      ["rocket", 0, false, true],
    ]
  );
  const full = trayModel(BOX, { ...S1, pieces: [{ id: 1, toy: "fan", x: 4 }, { id: 2, toy: "pad", x: 6.5 }] });
  assert.equal(full.free, 0);
  assert.ok(full.tiles.every((t) => !t.ok)); // no spot left: each tile waits, a toy for Boop too
  assert.equal(trayModel(BOX, { ...S1, slots: 0 }).on, false); // the Field: no tray
});

test("toys cost: each toy takes spots, a toy on Boop too, and the rocket takes two", () => {
  const own = { ...S1.owned, balloons: 1, rocket: 1 };
  assert.equal(toySpots(BOX, "fan"), 1);
  assert.equal(toySpots(BOX, "rocket"), 2);
  assert.equal(toySpots({ toys: { rocket: { spots: 3 } } }, "rocket"), 3); // the server's number wins
  // An empty build of two spots: each tile is ready, and each tile shows its cost
  const empty = trayModel(BOX, { ...S1, owned: own });
  assert.deepEqual(empty.tiles.map((t) => t.spots), [1, 1, 1, 1, 1, 2]);
  assert.ok(empty.tiles.every((t) => t.ok));
  // One fan on the course: one spot is left, so the rocket waits and the balloons are ready
  const one = trayModel(BOX, { ...S1, owned: own, pieces: [{ id: 1, toy: "fan", x: 4 }] });
  const tile = (m, k) => m.tiles.find((t) => t.key === k);
  assert.equal(one.free, 1);
  assert.equal(tile(one, "rocket").ok, false);
  assert.equal(tile(one, "balloons").ok, true);
  // The rocket on Boop takes both spots: no course toy fits, and its own tile takes it off again
  const rocket = trayModel(BOX, { ...S1, owned: own, pack: ["rocket"] });
  assert.equal(rocket.used, 2);
  assert.equal(rocket.free, 0);
  assert.equal(tile(rocket, "rocket").ok, true);
  assert.ok(rocket.tiles.filter((t) => t.key !== "rocket").every((t) => !t.ok));
});

test("a press picks the placed toy under it", () => {
  const pieces = [
    { id: 1, toy: "fan", x: 4 },
    { id: 2, toy: "pad", x: 6.5 },
  ];
  assert.equal(toyAt(BOX, pieces, 4.5, 0.3)?.id, 1);
  assert.equal(toyAt(BOX, pieces, 6.8, 0.5)?.id, 2);
  assert.equal(toyAt(BOX, pieces, 9.0, 0.3), null);
  assert.equal(toyAt(BOX, pieces, 4.0, 3.0), null); // high in the fan's air: not the toy
});

test("each toy's shape follows its physics", () => {
  const pad = toyShape("pad", { range: { length: 1.3, angle: -0.5, low: 0.04 } });
  assert.ok(Math.abs(pad.tall - (0.04 + 1.3 * Math.sin(0.5))) < 1e-9); // the tall end faces the launcher
  const mat = toyShape("mattress", { range: { length: 2.4, core_y: -0.1, soft: 0.38 } });
  assert.ok(Math.abs(mat.top - 0.48) < 1e-9);
  assert.deepEqual(toyShape("fan", { range: { radius: 1.4, height: 7 } }), { radius: 1.4, height: 7 });
});

// ---- Part 2: the same toys in the play room ----------------------------------------------

test("a room toy stands on the floor, inside the room, and a pad faces the room", () => {
  const room = { min: [-2.4, 0, -0.8], max: [2.4, 1.5, 0.8] };
  const fan = roomToySpec(HELLO, "fan", -1, room);
  assert.equal(fan.kind, "fan");
  assert.deepEqual(fan.pos, [-1, 0]);
  assert.equal(fan.params.toy, "fan");
  const left = roomToySpec(HELLO, "pad", -1.5, room);
  const right = roomToySpec(HELLO, "pad", 1.5, room);
  assert.ok(-Math.sin(left.angle) > 0.4, "a pad on the left throws to the right");
  assert.ok(-Math.sin(right.angle) < -0.4, "a pad on the right throws to the left");
  const mat = roomToySpec(HELLO, "mattress", 99, room);
  assert.equal(mat.kind, "foam");
  assert.ok(mat.pos[0] + roomToyHalf(HELLO, "mattress") <= 2.4, "kept inside the room");
  assert.equal(roomToySpec(HELLO, "rocket", 0, room), null);
});

test("the room has no count for a toy that the player owns, and none of a toy he does not own", () => {
  const toys = { owned: { fan: 1, pad: 2, mattress: 1, spring: 0 }, used: { fan: 4, pad: 1 } };
  assert.equal(roomToyLeft(HELLO, toys, "fan"), Infinity, "four fans in the room from one owned");
  assert.equal(roomToyLeft(HELLO, toys, "pad"), Infinity);
  assert.equal(roomToyLeft(HELLO, toys, "spring"), 0);
});

test("one fan and one pad in the room's bar: PIECES has no fan and no pad", () => {
  assert.deepEqual(
    PIECE_UI.map((u) => u.kind),
    ["plank", "peg", "spikes"]
  );
});

test("a room fan and a room pad have the size square and the strength arrow; the fan's arrow aims", () => {
  const room = { min: [-2.4, 0, -0.8], max: [2.4, 1.5, 0.8] };
  const fan = { id: 1, ...roomToySpec(HELLO, "fan", -1, room) };
  const pad = { id: 2, ...roomToySpec(HELLO, "pad", 1, room) };
  const spring = { id: 3, ...roomToySpec(HELLO, "spring", 0, room) };
  const mat = { id: 4, ...roomToySpec(HELLO, "mattress", 0.5, room) };
  const hf = handlePoints(fan);
  assert.equal(hf[HANDLE.END0], null);
  assert.ok(hf[HANDLE.END1] && hf[HANDLE.END1][1] > fan.pos[1], "the fan's arrow points up out of it");
  assert.ok(hf[HANDLE.SIZE]);
  assert.equal(hf[HANDLE.POWER], null);
  const hp = handlePoints(pad);
  assert.equal(hp[HANDLE.END0], null, "a toy pad has no end handles: it stands on the floor");
  assert.equal(hp[HANDLE.END1], null);
  assert.ok(hp[HANDLE.SIZE] && hp[HANDLE.POWER]);
  assert.deepEqual(handlePoints(spring), [null, null, null, null]);
  assert.deepEqual(handlePoints(mat), [null, null, null, null]);
  // The tune: a pad twice the size is twice as long and stands as low at its end; a fan aims
  // its air up to 60 degrees from straight up, and its body takes more floor
  const big = roomToySpec(HELLO, "pad", 1, room, { size: 2, power: 3 });
  const own = roomToySpec(HELLO, "pad", 1, room);
  assert.ok(Math.abs(big.length - 2 * own.length) < 1e-3);
  assert.equal(big.size, 2);
  assert.equal(big.power, 3);
  assert.equal(big.params.side, own.params.side);
  const tilted = roomToySpec(HELLO, "fan", -1, room, { angle: 2.0 });
  assert.ok(Math.abs(tilted.angle - ROOM_FAN_TILT) < 1e-3, "the aim stops at 60 degrees");
  assert.equal(tilted.pos[1], room.min[1], "an aimed fan still stands on the floor");
  const wide = roomToySpec(HELLO, "fan", -1, room, { size: 2 * fan.size });
  assert.ok(Math.abs(roomToyHalf(HELLO, "fan", wide.size) - 2 * roomToyHalf(HELLO, "fan")) < 1e-9);
  // The size square stops at the walls: the biggest fan still fits the room (server/toybox.py)
  const huge = roomToySpec(HELLO, "fan", -1, room, { size: 6 });
  assert.ok(huge && huge.size < 6, "the room caps the size");
  assert.ok(2 * roomToyHalf(HELLO, "fan", huge.size) <= room.max[0] - room.min[0]);
  // The save keeps a toy's tune, also at 1
  const save = buildSaveFromScene({ room: { min: room.min, max: room.max }, pieces: [{ ...pad, size: 1, power: 1 }] });
  assert.equal(save.pieces[0].size, 1);
  assert.equal(save.pieces[0].power, 1);
  const back = parseSave(JSON.stringify(save));
  assert.equal(back.pieces[0].size, 1);
});

test("a click on a room toy picks it, and a save keeps the toy's name", () => {
  const room = { min: [-2.4, 0, -0.8], max: [2.4, 1.5, 0.8] };
  const pieces = [
    { id: 4, kind: "fan", pos: [-1, 0], params: { toy: "fan" } },
    { id: 5, kind: "plank", pos: [1, 0.2], angle: 0, length: 0.6 },
  ];
  assert.equal(roomToyAt(HELLO, pieces, [-0.8, 0.2], room)?.id, 4);
  assert.equal(roomToyAt(HELLO, pieces, [1, 0.2], room), null, "a plank is not a toy");
  const save = buildSaveFromScene({ room: { min: room.min, max: room.max }, pieces });
  assert.deepEqual(save.pieces[0].params, { toy: "fan" });
  const back = parseSave(JSON.stringify(save));
  assert.deepEqual(back.pieces[0].params, { toy: "fan" });
  assert.equal(back.pieces[1].params, undefined);
});

test("part 3: a room spring is a flat plate that kicks with its own speed", () => {
  const room = { min: [-2.4, 0, -0.8], max: [2.4, 1.5, 0.8] };
  const sp = roomToySpec(HELLO, "spring", 0.4, room);
  assert.equal(sp.kind, "pad");
  assert.equal(sp.angle, 0, "a spring kicks straight up");
  assert.equal(sp.params.kick, 8);
  assert.ok(sp.pos[1] > 0.1 && sp.pos[1] < 0.15, "its plate stands over the floor");
  assert.equal(toyShape("spring", { range: { length: 0.9, height: 0.32 } }).height, 0.32);
});

test("part 3: the balloons and the rocket go on Boop, and they take spots of the build", () => {
  const build = { slots: 3, pieces: [{ id: 1, toy: "fan", x: 4 }], pack: ["rocket"], owned: { fan: 1, balloons: 1, rocket: 1 } };
  const m = trayModel(BOX, build);
  const by = Object.fromEntries(m.tiles.map((t) => [t.key, t]));
  assert.equal(m.free, 0);
  assert.equal(by.spring.ok, false, "a course toy needs a free spot");
  assert.equal(by.balloons.ok, false, "a body toy needs a free spot too (toys cost, 2026-12-09)");
  assert.equal(by.rocket.packed, true);
  assert.equal(by.rocket.ok, true, "a toy on Boop comes off with a click");
  assert.equal(toyFits(BOX, { x_min: 2, x_max: 30, no_place: [] }, "balloons", 6, []), false, "never on the course");
});

test("part 3: the body toys' view says when the balloons pop and the rocket burns", async () => {
  const THREE = await import("../../client/vendor/three/three.module.min.js");
  const { BodyToysView } = await import("../../client/src/body_toys_view.js");
  const v = new BodyToysView(new THREE.Group(), 1);
  const parts = [[0, 1.2, 0], [0, 0.9, 0], [0, 0.6, 0], [-0.3, 0.9, 0], [0.3, 0.9, 0]];
  const at = (i) => parts[i];
  assert.deepEqual(v.setState({ balloons: "lift", rocket: "ready", popped: 0, burns: 0 }), { pop: false, burn: false });
  v.update(1 / 60, at);
  assert.deepEqual(v.stats(), { balloons: true, rocket: true, flame: false, shreds: false });
  assert.deepEqual(v.setState({ balloons: "", rocket: "burn", popped: 1, burns: 1 }), { pop: true, burn: true });
  v.update(1 / 60, at);
  assert.deepEqual(v.stats(), { balloons: false, rocket: true, flame: true, shreds: true });
  for (let i = 0; i < 70; i++) v.update(1 / 60, at);
  assert.equal(v.stats().shreds, false, "the shreds fall and go");
  v.setState({ balloons: "lift", rocket: "", popped: 1, burns: 1 });
  v.update(1 / 60, at, 1.5);
  assert.ok(v.balloonMeshes.every((b) => b.position.y <= 1.5), "under the ceiling");
});

test("part 4: a spent spring's deck goes dark until the next launch", async () => {
  const THREE = await import("../../client/vendor/three/three.module.min.js");
  const { ToyboxView } = await import("../../client/src/toybox_view.js");
  const v = new ToyboxView({ group: new THREE.Group(), look: null });
  v.setBox(BOX);
  v.setBuild([{ id: 3, toy: "spring", x: 12.5 }], 0, 0);
  const deck = v.placed.get(3).obj.userData.deck;
  const orange = deck.material;
  v.setSpent([3]);
  assert.notEqual(deck.material, orange, "spent: dark");
  v.setSpent([]);
  assert.equal(deck.material, orange, "ready again: orange");
});

test("the toy box merge: a toy that he owns none of leads to the Shop, and the Shop has a Toys shelf", async () => {
  const { shopModel, SHOP } = await import("../../client/src/range_shop.js");
  const m = trayModel(BOX, { ...S1, owned: { fan: 1, pad: 1, mattress: 1, spring: 1, balloons: 0, rocket: 0 } });
  const by = Object.fromEntries(m.tiles.map((x) => [x.key, x]));
  assert.equal(by.rocket.shop, true, "no rocket: the tile leads to the Shop");
  assert.equal(by.rocket.ok, false, "and it does not go on Boop");
  assert.equal(by.spring.shop, false);
  assert.ok(SHOP.classes.some((c) => c.key === "toys" && c.kinds.includes("toy")));
  // SCENE.range.wallet.toys as the server sends it (server/toybox.py shelf_rows)
  const step = (level, name, value, price, line) => ({ level, name, value, price, line, helps_from: 1, dream: false });
  const wallet = {
    kit: [],
    toys: [
      { key: "fan", name: "Fan", kind: "toy", level: 1, worn: 1, wear_min: 0, top: 2, value: 2, price: 380, text: "Lifts him.",
        tiers: [step(0, "1 fan", 1, null, "Up to 1"), step(1, "2 fans", 2, 60, "Up to 2"), step(2, "3 fans", 3, 380, "Up to 3")] },
      { key: "rocket", name: "Rocket", kind: "toy", level: 0, worn: 0, wear_min: 0, top: 1, value: 0, price: 230, text: "A blast.",
        tiers: [step(0, "No rocket", 0, null, ""), step(1, "Rocket", 1, 230, "On Boop")] },
    ],
  };
  const shop = shopModel({ wallet, moneyCents: 50000 });
  const toys = Object.fromEntries(shop.classes.find((c) => c.key === "toys").items.map((x) => [x.key, x]));
  assert.equal(toys.fan.shelf.own.name, "2 fans", "Yours: how many he owns");
  assert.equal(toys.fan.shelf.next.name, "3 fans");
  assert.equal(toys.fan.shelf.next.state, "buy");
  assert.equal(toys.fan.shelf.later, null, "the top step: no Later place");
  assert.deepEqual(toys.fan.shelf.others, [], "a toy is not worn: no lower counts to put on");
  assert.equal(toys.rocket.shelf.own, null);
  assert.equal(toys.rocket.shelf.next.name, "Rocket");
  assert.equal(shop.canBuy, 0, "the gold dot counts the kit only");
});
