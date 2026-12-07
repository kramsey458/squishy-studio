# Squishy Studio

A real-time 3D soft-body physics sandbox, in the spirit of the classic
desktop-buddy toy boxes. The star is **Boop**, a squishy soft-body character
who lives in a small toy lab. Grab Boop, poke, throw, squash, and play with an
escalating box of toys.

Boop is a volumetric soft body solved by the released
[NeDO](https://github.com/zhojyu/nedo) (Neural Deformable Optimizer) checkpoint
on a local NVIDIA GPU. Physics runs in one Python process under WSL2. A browser
page draws the scene with three.js and plays synthesised sound.

**Status: under construction.** The vision and the plan are in
[`docs/ROADMAP.md`](docs/ROADMAP.md). Build progress is in
[`docs/STATE.md`](docs/STATE.md). The final report will be in `docs/REPORT.md`.

## Layout

| Path | Contents |
|---|---|
| `third_party/nedo/` | Vendored NeDO solver, with `PATCHES.md` |
| `physics/`, `server/`, `tools/` | Game energies, simulation server, measurement tools |
| `assets/` | Boop's procedural model, mesh generator and generated mesh |
| `client/` | three.js WebGL2 client and Web Audio |
| `launcher/` | One-click Windows launcher |
| `tests/` | Physics tests (WSL) and browser tests (Windows, Playwright) |
| `docs/` | State, protocol, benchmarks, report |

## Licence

Apache-2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
