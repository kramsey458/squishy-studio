# Work log: the force economy, version 0

Agent: opus. Date: 2026-12-06. Task: the architecture of "force pays"
(`docs/ROADMAP.md`, "The game: force pays"), playable in the web preview with
the CPU stand-in. Design and numbers: `docs/GAME.md`. Wire: `docs/PROTOCOL.md`
§6.

All runs: CPU, one thread (`OMP_NUM_THREADS=1` and the BLAS threads), Windows
`.venv`. No GPU, no browser on this PC. Git: read-only (the orchestrator
commits; it committed a first snapshot as 7c7c712).

## What was built

| File | Content |
|---|---|
| `server/economy.py` | new, pure: force report types and builder, reward engine, ledger, catalog (the registry), challenges, save with migrations, `Economy` |
| `server/core.py` | small hook (in 7c7c712): `self.economy`, `SCENE.economy`, the commands `buy` and `restore_economy`, `on_tick` after the dedup of events, `restore_unlocks` joins the lists, `test_seed` resets |
| `server/protocol.py`, `client/src/protocol.js` | `EV_REWARD = 12`, the reason bits and shifts (in 7c7c712) |
| `client/src/economy.js` | new: view model, units, pop text, save as text, save policy |
| `client/src/economy_hud.js` | new: money card, panel (shop, ways, challenges, records, save), pops, prices on locked tools, buy on a second tap |
| `client/src/main.js` | 2 lines: import and `mountEconomyHud(...)` after `state.onEvent` |
| `tests/server/test_economy.py` | new: 42 tests (pure, stand-in end to end, fake tool, exploits, save migration) |
| `tests/server/economy_sim.py`, `measure_economy.py` | scripted player through the wire; 60 s measurement for three players |
| `tests/e2e/test_economy.mjs` | new: 7 Node tests |
| `docs/GAME.md`, `docs/PROTOCOL.md` §6 | design, formula, rules, open questions; the wire additions |

## Calibration on the stand-in (what changed and why)

The first 60 s run paid $1,090 (one fling $174). Causes and fixes:

- Records paid by the unit (force record ×$0.01 per N). Now by doubling,
  at most $2 for one act.
- One big hit found up to five challenges at once. Now one pays per measure.
- Closing speeds of 10 to 20 m/s from single vertices. A prop's speed is now
  bounded by its speed from positions plus the core speed, and capped at 12.
- A "push" was found just after a grab ended. Now not within 0.15 s of a grab.
- Combos chained across 6 s of bounces. Now 0.6 s, landings excluded, at
  most ×1.5.
- `tear_progress` is 0.2 at rest and 0.5 at the first landing. Stretch now
  starts at 0.6 and is capped at 1.0.
- Repetition paid almost like variety. Weights 0.08 / 0.20 / 0.50 and a
  half-life of 90 s: the same fling now pays $0.33 in the last 15 s of a
  minute.

Measured after (stand-in of 2026-12-06): varied $78.39, repeat $63.54, idle
$0.00 in 60 s. The shared `server/toy_backend.py` changes under other
sessions: the same script paid $93.35 an hour before. Re-measure after each
change of the stand-in.

## Decisions from the origin study (orchestrator, four passes)

Next price always on screen; firsts pay once, repeats decay, no punishment;
laws are shop entries; the save is versioned, keeps unknown fields, exports as
text, migrates; meaning after the shop is empty (records, 106 ways, 23
challenges); no timers or waits; a one-line hint on every entry; optional
challenges judged by the physics; a combination of two things is a new way
(`with:<other>:<context>`); nothing bought is taken away (an import joins
`owned`); a place for Boop's state (`buddy`); one top prize (the laws lab,
planned, $1,500); a test of a player who does nothing.

## Browser check (helper Mac, headless Chromium, built preview)

`tests/tools_mac/jobs/economy_hud.cjs`, jobs `opus-econ-hud2` and `-hud3`:
ready in 1.8 s, 0 console errors. The card shows "Next: Bowling ball $40.
Need $40.00 more." and 12 prices on 12 locked tools. Three mouse flings earned
$17.86 (8 rewards) and pops showed at the impact point ("+$5.70 · 308 N new ·
record · air"). An imported save gave $100.00. The first tap on Bowling only
asked, the second bought it ($60.00 left). The save came back after a page
reload (Bowling still owned). The panel showed 23 challenges. At 390×844 the
card fits (374 px wide, no side scroll). A fix after `-hud2`: a pop at the
screen edge was cut off, and now it is clamped by its own width.

## Not verified

- Touch play on a real phone and WebKit. Reduced motion (no rise) was not
  looked at in a browser.
- The money constants are tuned on stand-in estimates (GAME.md §5).

## Open

- Board issue 19 to neon-server: outputs the stand-in could give to the force
  report.
- The laws lab could read `laws/registry.py` (seven law records with titles
  and hints) when it is built.
- `tests/server/test_visceral_and_nail.py` (another session's new file) has 2
  failures on the shared tree; it tests the stand-in body only.
