# Work log: paper lab A (the living and sensing papers)

Agent: opus (researcher, Lab A). Date: 2026-12-06. Task: cards for papers 01, 09, 10, 11, 12, 15,
16, 17, 18 of `.local/research/papers/INDEX.md`, and the build of paper 01.

## Sources

Every card was written from the paper's own PDF (author or publisher copy), read as text, and for
paper 01 also from the rendered equation pages. Two Pixar PDFs (papers 01 and 17) were read from the
Internet Archive copy, because the Pixar library address now redirects to a generic page. No code
from any paper's repository was read or used.

## Cards (private, `.local/research/papers/`)

| # | File | Viable | Next build |
|---|---|---|---|
| 01 | `01-dynamic-kelvinlets.md` | yes, built | wire the snippet below; check in a browser |
| 09 | `09-deformable-objects-alive.md` | partly | example rest poses plus an energy governor (physics) |
| 10 | `10-soft-body-locomotion.md` | partly | fibre active stress, renormalised per piece after a tear (physics) |
| 11 | `11-softcon.md` | partly | a nerve cord (CPG plus propagation) as the motor action space (training) |
| 12 | `12-complementary-dynamics.md` | yes | projection of NeDO updates off the pose rig (physics); client part built |
| 15 | `15-foleyautomatic.md` | yes | sliding and rolling audio-force, barycentric gains (client) |
| 16 | `16-pseudo-haptic-feedback.md` | yes | stiffness from the body, presets spaced by 2 JND (client) |
| 17 | `17-phong-deformation.md` | yes | fine skin embedded in the 12,660 tets (client) |
| 18 | `18-subspace-neural-physics.md` | partly | subspace predictor as the NeDO warm start (training, physics) |

## Build: `client/src/skin_waves.js` (paper 01)

New files only: `client/src/skin_waves.js`, `tests/e2e/test_skin_waves.mjs`. No existing file changed.

What it does: each protocol v1 `impact` event with closing speed 0.3 m/s or more starts a regularised
impulse dynamic Kelvinlet (eqs. 8 to 10 of the paper) at the event position, with the event impulse
along the event normal. The wave speeds come from the preset (E 25 to 400 kPa, nu 0.4, rho 1000):
S 2.99 to 11.95 m/s, P = sqrt(6) S. Output: a displacement per vertex, bounded (|u| at most 6 mm,
inward at most 2 mm), with the part that moves the body as a whole removed (mean or affine).
Distance: the straight line (bulk waves travel through the volume); option "hybrid" raises it where
the skin path shows a gap of air. Off by default (`enabled: false`).

Run: `node --test tests/e2e/test_skin_waves.mjs` (15 tests, about 10 s; single thread).

Measured (Node 24, this PC; the CPU was at 100 % load from other work, so the cost is the best of 5
calls per frame):

| Item | Result |
|---|---|
| Time integral of the impulse field against the static Kelvinlet (independent check) | within 2 % at r = 0.5e to 4e |
| S peak arrival against r / beta, 4 presets, r 0.05 to 0.35 m | within one frame (within 0.3 ms in the probe) |
| P front arrival against r / alpha | within one frame |
| d log u / d log r of the S peak | -0.895 (0.1 to 0.2 m), -0.950 (0.25 to 0.4 m); the paper's far field is -1 |
| Bounds on Boop's mesh (impulse up to 10^4 N s, 8 waves, 4 presets, both distance modes) | hold; no NaN |
| Float32 shader form against float64 | worst 0.012 % of the local peak |
| Cost, one Gummy wave, 3,004 vertices (1,528 on the skin) | mean 0.158 ms, p99 0.287 ms |
| Cost, 8 Jelly waves at once | mean 0.606 ms (use the shader form above 4 waves) |
| Cost of a spawn | chord 0.01 to 0.05 ms; hybrid 0.14 to 0.30 ms |
| Physical amplitude, 17 N s floor hit, gain 1 | 24 to 65 mm at 0.1 to 0.3 m (Gummy); hence gain 0.12 and the bounds |

Not verified: the look and the frame cost in a browser (no browser on this PC by order).

## Wiring snippet (not applied: `client/src/scene.js` belongs to neon-client and is in use)

```js
// scene.js, imports
import { SkinWaves } from "./skin_waves.js";

// where SurfaceBuffers is (re)built for maxVerts:
this.skinWaves = new SkinWaves(maxVerts, { enabled: this.feelSettings.skinWaves === true });
this._skinWavePos = new Float32Array(maxVerts * 3);

// after each TOPOLOGY or TOPO_DIFF is applied (names of the triangle fields to check):
this.skinWaves.setSurface(state.nVerts, state.tris, state.nTris);

// when SCENE.settings.preset changes:
this.skinWaves.setPreset(settings.preset);

// in the event loop, next to `if (ev.type === EVENT_TYPE.IMPACT ...)` (soft-body impacts only):
if (ev.type === EVENT_TYPE.IMPACT) {
  this.skinWaves.addImpact(ev, snap.sim_time, snap.pos, state.body, state.piece);
}

// each frame, before this.surfaceBuffers.updatePositionsAndNormals(drawPos, ...):
// sim time of the drawn frame (interpolated), so slow motion slows the waves
const tSim = prevSnap.sim_time + (frame.alpha ?? 1) * (currSnap.sim_time - prevSnap.sim_time);
const d = this.skinWaves.update(tSim, this.surfaceBuffers.skinNormals); // last frame's normals
if (this.skinWaves.stats.evaluated > 0) {
  const out = this._skinWavePos; // never write into frame.pos
  const n3 = state.nVerts * 3;
  for (let k = 0; k < n3; k++) out[k] = drawPos[k] + d[k];
  drawPos = out;
}
```

During a replay (`replayBuffer.playing`), feed the replay's sim time, so the wave plays in 0.25x.
For more than 4 waves at once, use `SKIN_WAVES_GLSL` in the skin material's vertex shader (uniform
arrays of 8 waves) instead of the CPU loop.

## Corrections to the index

- 01: Article 81 (August 2018); Pixar Technical Memo 18-05.
- 09: the paper's own table shows 0.57 to 21.7 s of compute per second of motion at 54 to 1,128 DOF:
  mostly slower than real time. The "real time" of the twist is ours to make, not the paper's.
- 10: the project page lists a fourth author (Yuting Gu); the PDF lists Tan, Turk and Liu.
- 11: Article 208, DOI 10.1145/3355089.3356497; the simulator is projective dynamics; CPU only.
- 12: DOI 10.1145/3414685.3417819, Article 179; the prototype is not real time (0.003 to 359 s a frame).
- 15: pp. 537-544, DOI 10.1145/383259.383322.
- 16: pp. 83-90, DOI 10.1109/VR.2000.840369; the device is isometric (a Spaceball), not a mouse.
- 17: Article 56, DOI 10.1145/3386569.3392371.
- 18: the paper gives two ranges for its speed-up: 300 to 4000x (abstract) and 300 to 5000x (Figure 1).

## Open questions for other agents (filed on the board, 2026-12-06)

- neon-server: is the `param` of an `impact` event the closing (normal) speed or the total relative
  speed? The skin-wave gate and the sliding sound of card 15 depend on it.
- neon-client: the pseudo-haptic presets are below the 13.4 % stiffness JND of paper 16 (adjacent
  presets differ by 7 %, 7 % and -3 % at 10 cm extension; Dough feels softer than Rubber).
