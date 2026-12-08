// The pieces and the cracks of the Range's look (client/src/range_look/pieces.js): the pure parts, with no WebGL.
import test from "node:test";
import assert from "node:assert/strict";

import { PIECES, crackPath, crackSeverity, pieceKind } from "../../client/src/range_look/pieces.js";
import { REPLAY_WORDS, RANGE_CSS } from "../../client/src/range_look/ui.js";
import { glyph } from "../../client/src/range_look/ui_icons.js";

test("a crack starts at the sim's near-miss share and is full before the break", () => {
  assert.equal(crackSeverity(0.2), 0);
  assert.equal(crackSeverity(PIECES.crackFrom), 0);
  assert.ok(crackSeverity(0.7) > 0.4 && crackSeverity(0.7) < 0.6);
  assert.equal(crackSeverity(PIECES.crackFull), 1);
  assert.equal(crackSeverity(1.4), 1);
  assert.equal(crackSeverity(undefined), 0);
});

test("a crack stays on its barrier, also for a hit at an end, and grows with the hit", () => {
  for (const mat of ["cardboard", "wood", "brick", "glass"]) {
    for (const len of [0.5, 2.3, 4, 9]) {
      for (const hitT of [-0.5 * len, -0.2, 0, 0.5 * len, 40]) {
        for (const sev of [0, 0.5, 1]) {
          const p = crackPath(mat, sev, len, hitT);
          assert.ok(p.x0 >= -0.5 * len && p.x1 <= 0.5 * len && p.x1 > p.x0, `${mat} ${len} ${hitT}`);
          assert.ok(p.cx >= p.x0 - 1e-9 && p.cx <= p.x1 + 1e-9);
          for (const [x, y] of p.pts) {
            assert.ok(x >= p.x0 - 0.06 && x <= p.x1 + 0.06, `${mat} along`);
            assert.ok(Math.abs(y) <= PIECES.halfW, `${mat} across`);
          }
        }
      }
    }
    const small = crackPath(mat, 0, 9, 0);
    const big = crackPath(mat, 1, 9, 0);
    assert.ok(big.x1 - big.x0 > small.x1 - small.x0);
    assert.ok(small.x1 - small.x0 >= PIECES.minM - 1e-9 && big.x1 - big.x0 <= PIECES.maxM + 1e-9);
  }
  // Each solid material has a fissure with corners: it must not read as a straight groove
  for (const mat of ["cardboard", "wood", "brick"]) {
    const ys = new Set(crackPath(mat, 0.5, 4, 0).pts.map((q) => q[1].toFixed(3)));
    assert.ok(ys.size >= 2, mat);
  }
});

test("each piece of the sim has a shape of its material", () => {
  assert.equal(pieceKind("cardboard", 2, [0.02, 0.5, 0.5]).kind, "leaf");
  assert.equal(pieceKind("glass", 0, [0.02, 0.5, 0.5]).kind, "pane");
  assert.equal(pieceKind("glass", 1, [0.02, 0.2, 0.2]).kind, "shard");
  assert.equal(pieceKind("wood", 0, [0.05, 0.9, 0.2]).kind, "plank");
  assert.deepEqual(pieceKind("brick", 1, [0.06, 0.1, 0.1]), { kind: "brick", bricks: 1 });
  const low = pieceKind("brick", 0, [0.12, 0.2, 0.5]);
  const high = pieceKind("brick", 0, [0.12, 0.4, 0.5]);
  assert.equal(low.kind, "course");
  assert.ok(high.bricks > low.bricks && low.bricks >= 4);
  // The sleep and hit flags do not change the shape
  assert.equal(pieceKind("glass", 1 | 4 | 8, [0.02, 0.2, 0.2]).kind, "shard");
});

test("the card names the replay and its key, with a mark of its own", () => {
  assert.equal(REPLAY_WORDS.key, "V");
  assert.ok(REPLAY_WORDS.button.length > 0 && REPLAY_WORDS.button.length < 12);
  assert.ok(REPLAY_WORDS.title.includes("V"));
  assert.notEqual(glyph("replay"), glyph("no-such-mark"));
  assert.ok(RANGE_CSS.includes(".rg-replay-btn"));
});
