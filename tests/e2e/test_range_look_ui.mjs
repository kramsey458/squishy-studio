// The Range interface's pure parts (client/src/range_look/ui.js, ui_icons.js) with no DOM.
import test from "node:test";
import assert from "node:assert/strict";

import { CUES_KEY, LONG_WORDS, RANGE_CSS, cuesNow } from "../../client/src/range_look/ui.js";
import { glyph, hasArt, itemArt } from "../../client/src/range_look/ui_icons.js";

test("a first-time cue shows one time, when it matters", () => {
  // Loadout: when its button shows, until the player opened it
  assert.deepEqual(cuesNow({}, { hasKit: false }), { loadout: false, long: false });
  assert.equal(cuesNow({}, { hasKit: true }).loadout, true);
  assert.equal(cuesNow({ loadout: 1 }, { hasKit: true }).loadout, false);
  // The long stages: when the last stage is clear, until the player is on one
  assert.equal(cuesNow({}, { allClear: false }).long, false);
  assert.equal(cuesNow({}, { allClear: true }).long, true);
  assert.equal(cuesNow({}, { allClear: true, course: "viaduct" }).long, false);
  assert.equal(cuesNow({ long: 1 }, { allClear: true }).long, false);
  assert.equal(cuesNow(null, { allClear: true, hasKit: true }).long, true);
  assert.ok(CUES_KEY.startsWith("squishy_range_look"));
});

test("the launcher switch has a mark for each device, and the words are plain", () => {
  for (const name of ["sling", "cannon", "kit", "stages", "shop"]) assert.ok(glyph(name).includes("<svg"), name);
  // An unknown name gives the fallback mark, so the two devices must not be equal to it
  assert.notEqual(glyph("sling"), glyph("no-such-mark"));
  assert.notEqual(glyph("cannon"), glyph("no-such-mark"));
  assert.notEqual(glyph("sling"), glyph("cannon"));
  assert.ok(hasArt("sling") && itemArt("sling", 1).includes("<svg"));
  assert.ok(RANGE_CSS.includes(".rg-cue") && RANGE_CSS.includes(".rg-drawer-head") && RANGE_CSS.includes(".rg-card-note"));
  for (const w of Object.values(LONG_WORDS)) assert.ok(w.length > 0 && w.length < 60);
});
