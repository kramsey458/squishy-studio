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
12. **The merge with the controls pass (integrate-3, 2026-12-07).** The toys
    now fly with the slingshot (`throw_prop`), not with a held press. So the
    throw upgrades must reach it: "Faster throws" scales the slingshot's speed
    range on the client and the server cap follows; "Heavier toys" sets the
    mass of a `throw_prop` toy; "Quick charge" now gives full power with a
    shorter pull (11 % of the pull for each level), because the slingshot has
    no hold time. The Slap is the free "poke" tool and the bat keeps its
    price, so no new tool needed a price. The shop words follow the new
    gestures. Choice for stable play: the low end of the speed range rises,
    the full-pull speed stays, as for the held throw.

## Gates

The table is in `docs/GAME.md` §10.10. The 2 h run (R3)
was stopped when the owner asked to focus on the loop (2026-12-07). The last
HUD job (ramp-hud4) ran on the final build: no console error, no touch target
under 44 px.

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
  paid $150, and minutes 3 to 5 fell to $64. A breakdown by kind showed
  why: in minute 2, goals paid $52.90 and firsts and ranks $32, beside $58.60
  of hits. Pay from hits alone rose 3.6 times by minute 20, but the extras
  of the first minutes held the ratio down. Goals came in a flood (about 9 in
  minute 2, then none in minutes 4 and 5).
- Four variants of the data, run side by side on one seed, all passed R2
  (3.2 to 5.6). Tuning F (rank +20 %, goals from $1 growing 15 % a goal,
  smaller firsts, Bigger pay from $50) then failed on seeds 8 and 9 (2.37,
  2.40). One seed is not enough: the pay of one minute swings by 40 % (a rank
  prize, a goal prize), so the gate needs a rise of 4 times or more to pass
  on every seed.
- Stars: 37 of 40 stars came in the first minute, then 3 in 24 minutes. Bests
  stop growing once the player hits as hard as the tools allow. The first
  tiers went up, and lifetime totals (paid hits, ways found, goals done) on
  the 1-2.5-5 scale give stars at the scale of minutes and sessions. First
  minute now: 6 to 8 stars.
- Goals that count things now need more with all goals done (x 1.08 a goal,
  at most x 3).
- R4: the narrow phone room paid 23 to 28 % less in the first minute. The
  scripted drag went 0.9 m from the centre, through the wall of a 1.3 m room.
  A player cannot drag Boop through a wall, so the scripted drag now stops
  0.2 m inside the walls. With that and the new tiers, the first minute was
  $51.84, $55.13 and $61.53 in the three rooms (at most 9.5 % from the mean).
- The full server suite had 6 failures in the replay tests
  (`test_cmdlog_replay_bit_equal_*`). Cause: the snapshot's HITCH flag comes
  from the wall clock (a tick over its budget), and the test does not clear
  it. Under load (gate runs of this branch and other sessions) a slow tick
  sets it in one replay and not in the other. Proof: the base commit 89553f0
  failed 1 of 3 runs at the same time and load, this branch 0 of 3. The
  economy adds 0.025 ms to a tick (0.074 ms against 0.049 ms). The fix belongs
  to the owner of those tests: clear `SNAP_FLAG_HITCH` in `_normalised`.
- Second round, three variants on seeds 7, 8 and 9 (21 min): h1 (rank
  +25 %, rank prize $0.50 a rank, Bigger pay +35 % a level) passed R2 on each
  seed (6.18, 4.96, 8.61), with every purchase gap after the first inside
  20 s to 4 min. Faster variants (Bigger pay price growth 1.4) gave more
  gaps under 20 s. The first purchase came at 17.8 to 18.4 s; the bowling
  ball now costs $50 (was $40), so the first step is about 20 s away too.
