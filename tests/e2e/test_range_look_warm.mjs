// The warm-ups of the Range's look: the trees' sheet waits for a real frame, and the warm set has
// one piece of each shape. No WebGL: a stand-in renderer counts its draws.
import test from "node:test";
import assert from "node:assert/strict";

import { LookFlats } from "../../client/src/range_look/flats.js";
import { WARM_MATS, WARM_PIECES, pieceKind } from "../../client/src/range_look/pieces.js";

/** ``real``: the renderer draws (true), or it only builds programs as the warm-up pass does (false). */
function standIn() {
  const r = {
    real: true,
    info: { render: { frame: 0 } },
    drawn: [],
    target: null,
    autoClear: true,
    getRenderTarget: () => r.target,
    setRenderTarget: (t) => (r.target = t),
    getClearColor: (c) => c,
    getClearAlpha: () => 1,
    setClearColor: () => {},
    render: (scene) => {
      if (!r.real) return;
      r.info.render.frame += 1;
      r.drawn.push({ target: r.target, material: scene.children[0].material });
    },
  };
  return r;
}
const TONES = { shade: 0x112211, base: 0x224422, lit: 0x447744 };
const LOOK = { sun: { color: 0xffffff, power: 1 }, hemi: { sky: 0xffffff, ground: 0x333333, power: 1 } };

test("the trees' sheet is not painted in setStage, and a warm-up pass leaves it waiting", () => {
  const r = standIn();
  const f = new LookFlats(r, 8);
  f.setStage(LOOK, "poplar", TONES, TONES);
  assert.equal(r.drawn.length, 0, "setStage paints nothing");
  assert.equal(f.sheet, null);
  r.real = false; // the first frame of the Range is a warm-up pass (shader_warm.js)
  f.prepare();
  assert.equal(f.sheet, null, "a warm-up pass paints nothing");
  assert.equal(r.target, null, "the render target is as it was");
  r.real = true;
  f.prepare();
  assert.equal(r.drawn.length, 1);
  assert.ok(f.sheet && f.uniforms.uSheet.value === f.sheet.texture);
  f.prepare();
  assert.equal(r.drawn.length, 1, "a painted sheet is not painted again");
});

test("one paint material serves each kind and size, so its program is built one time", () => {
  const r = standIn();
  const f = new LookFlats(r, 8);
  f.setStage(LOOK, "poplar", TONES, TONES);
  f.prepare();
  const first = f.sheet;
  f.setStage(LOOK, "pine", TONES, TONES);
  assert.equal(f.sheet, first, "the old sheet shows until the next frame");
  f.prepare();
  assert.equal(r.drawn.length, 2);
  assert.equal(f.sheet, first, "a new kind is painted in place");
  let gone = 0;
  first.dispose = () => (gone += 1);
  f.setDetail(256);
  f.prepare();
  assert.equal(r.drawn.length, 3);
  assert.notEqual(f.sheet, first);
  assert.equal(f.sheet.width, 256 * f.uniforms.uGrid.value.x);
  assert.equal(gone, 1, "the sheet of the old size is freed");
  assert.ok(r.drawn.every((d) => d.material === r.drawn[0].material));
  f.setStage(LOOK, "pine", TONES, TONES);
  f.prepare();
  assert.equal(r.drawn.length, 3, "the same kind is not painted again");
});

test("the warm set has one piece of each shape of each material", () => {
  const kinds = new Set(WARM_PIECES.map(([mat, flags, half]) => pieceKind(mat, flags, half).kind));
  assert.deepEqual([...kinds].sort(), ["brick", "course", "leaf", "pane", "plank", "shard"]);
  assert.deepEqual([...new Set(WARM_PIECES.map((p) => p[0]))].sort(), [...WARM_MATS].sort());
});
