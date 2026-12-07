# Work log: the progress ramp and fair pay (branch `ramp`), 2026-12-06

Base 89553f0. Design: `docs/GAME.md` version 1 (§9 and §10). Code:
`server/ramp.py` (new), `server/economy.py`, `client/src/economy.js`,
`client/src/economy_hud.js`. Wire: `docs/PROTOCOL.md` §9. Tools:
`tests/server/ramp_gates.py`, `tests/server/measure_economy.py --table`,
`tests/server/read_play_log.py`, `tests/tools_mac/jobs/ramp_hud.cjs`.

## Decisions, with reasons

1. **The ramp is a pure module beside the economy.** `server/ramp.py` has no
   clock, no I/O and no chance. The same reward stream gives the same ranks,
   goals and stars, so a command-log replay stays exact. `Economy` owns the
   money and calls the ramp.
2. **Echo rule for room fairness.** A small room paid more because Boop
   bounces more after one fling. An act is now a press, a release or a
   command of the player (`core.act_seq`). The first hit after an act pays in
   full. Each later hit with no new act pays half the one before, finds no new
   way and does not grow a combo. Stretches follow the same rule (a prop stuck
   inside Boop stretched it again and again).
3. **One calibration block.** All money numbers that depend on the scale of
   force are in `CALIBRATION` (`server/economy.py`): the reference force and
   impulse, the floors, the speed cap, the body mass. Book tiers, hit sizes
   and the base pay read it. A new backend sets this block with
   `measure_economy.py --table`.
4. **No start-again loop (prestige).** The task says that nothing bought is
   ever lost. A reset that takes upgrades away breaks that rule, so the
   endless part is "Bigger pay" (no top level), ranks, endless book tiers
   ("Best minute of pay", every run measure) and goals whose need grows.
5. **Plain "Rank N" with no titles.** Titles are words to learn. A number and
   a bar need none.
6. **Stars replace the old challenges.** The record book has tiers for each
   measure; a star pays once and adds +0.5 % to all pay. The old `feat:` keys
   stay readable in old saves and count as given (no second pay).
7. **Physical upgrades only on a backend that can apply them.** An upgrade
   with a boost is on sale only when the backend lists it in `BOOSTS`. The
   backend clamps each boost to its `HELLO.limits`, and the shop says the
   limit in words.
8. **The Range as the main line, with no code for each measure.** A run record
   of any measure names gives a book entry (1-2.5-5 stars with no end), a goal
   in a fourth slot ("run") and pay. Places for the Range's physical upgrades
   are rows of data, off sale until a backend lists their boosts.
9. **One message line for locked tools.** The old build showed a toast at the
   top and the same text in the hint bar. Now a locked tool, a buy question
   and an error go to one line under the ramp strip, with a close button, and
   the line wraps (no cut text).
10. **Pops in plain words.** "+$7.12 Hard hit" and tags "first time", "best
    ever", "combo ×3", "in the air". No "kN", "new" or "record". Force in
    newtons stays in the record book, with one line that says what a newton is.
11. **The blue ring on the wall is not part of the pop.** It is the shockwave
    ring of `client/src/vfx.js` (colour 0x38bdf8, a poke ripple). The ramp
    does not change it. Its owner can decide whether it needs a word.

## Gates

(Filled in as each gate is measured. Each number comes from a committed tool.)

## What failed, and what was changed

- First run of the progressor: $1,517 in the first minute, nearly all goal
  prizes (a goal-aware player did a goal every 4 s) and 45 stars. Goal prizes
  went from $8 to $3 (growth 0.15 to 0.05 per goal done), goal needs up, stars
  pay $0.25 (was $1) and add +0.5 % (was +2 %).
- Second run: pay fell from $241 in minute 1 to about $25 a minute later.
  Freshness cut a varied player to about 17 % (n counted every hit of the
  same party for 90 s). Weights 0.08/0.20/0.50 became 0.03/0.12/0.40 and the
  half-life 45 s. A spammer of one act still goes to nothing.
- After that retune the test "a prop stuck inside Boop" failed (61 cents in
  6 s): the stuck prop stretched Boop, and stretches had no echo rule. Fixed
  (decision 2).
- 25 min progressor after retune 2: R1 passed (median gap 1.1 s, longest
  82.6 s), R2 failed (minute 20 paid 1.98 times minute 2, gate 3). Minute 0
  was $99.50 of firsts, $69.70 of goals, $25.90 of records, $14.60 of stars
  and only $36.90 of plain hits. Retune 3: firsts $0.25 and $0.50, records at
  most $0.50 an act, stars $0.15, goals $2, ranks $1, "Bigger pay" from $40
  with +30 % a level.
- 25 min progressor after retune 3: R2 ratio 1.40 (worse). Minute 2 still
  paid $150, and minutes 3 to 5 fell to $64. Diagnosis in the next entry.
