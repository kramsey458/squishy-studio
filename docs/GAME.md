# The game: force pays (version 1)

The owner's words (2026-12-06): money "for the amount of physical
force/newtons applied to Boop", so that the player explores the soft body
physics. A fist is one example of a tool, not a core part. And: "creating an
addicting exciting progress filled core gameplay loop is a prime goal".

Version 0 was the economy: force pays, and money buys ways to apply force.
Version 1 adds the ramp: a loop that grows with no end, with one clear next
step on the screen at all times (§10), and fair pay in each room and on each
backend (§9).

Code: `server/economy.py` (money, pure, no I/O), `server/ramp.py` (the ramp,
pure, no I/O), `client/src/economy.js` (view model), `client/src/economy_hud.js`
(screen). Wire: `docs/PROTOCOL.md` §6 and §9. Tests:
`tests/server/test_economy.py`, `tests/server/test_ramp.py`,
`tests/e2e/test_economy.mjs`. Tools: `tests/server/ramp_gates.py`,
`tests/server/measure_economy.py`, `tests/server/read_play_log.py`,
`tests/tools_mac/jobs/ramp_hud.cjs`.

## 1. The loop

Do something to Boop → the solver measures what Boop's body received → money
→ buy one more way to apply force (a tool, a toy, a law of physics) or an
upgrade → new ways to find → more money. Goals, ranks and the record book sit
on the loop and give a next step at each moment (§10). Rules that do not
change:

- The reward comes from the physics, never from the tool. The force report
  (`ForceReport`) has no tool field. A test registers a fake tool
  (`test_hammer`) that no reward code knows, buys it with the `buy` command,
  and earns money with it.
- No timers, no forced waits, no pay walls, no ads, no chance on a purchase.
  The economy runs inside the server core, so the web preview plays offline.
  A bought thing is never taken away (an import joins the owned lists).
- Sandbox unlocks everything and pays nothing. Nothing is recorded there.
  The strip says "Sandbox is on: every tool is free and nothing pays" and has
  a "Turn off" button.
- The view never moves for money: no camera motion, no full-screen flash.
  A reward is a small pop at the impact point, in plain words: "+$1.20 Hard
  hit", with tags "first time", "best ever", "combo ×3", "in the air". Force
  in newtons is in the record book, not on the pop.
- A player who does nothing earns $0.

## 2. The reward function

One hit is the contact of one body with one party (a wall, the floor, a prop,
another body, or a push with no party), summed over 0.1 s. It pays once:

    pay = [ b·(F / F_ref)^0.75 · fresh · combo · air · echo  +  firsts  +  min(records, $0.30) ] · attention · factor

| Term | Meaning | Data (`TUNING`, `CALIBRATION`) |
|---|---|---|
| `b·(F/F_ref)^0.75` | base: grows slower than force, so a big hit pays more but not linearly | `base_dollars` 1.5, `force_ref_n` 1000 N, `force_exponent` 0.75, floors 50 N and 0.6 m/s |
| `fresh` | `exp(−Σ w·n)`: n counts earlier acts at 3 likeness levels (same party; same party and part; same party, part, direction and context). n halves every 45 s of game time | weights 0.03 / 0.12 / 0.40 |
| `combo` | hits less than 0.6 s apart: +0.1 each, at most ×1.5. A landing on the floor is not part of a combo | `combo_*` |
| `air` | flight before the hit: 1 + 0.5 per second, at most 2 s | `air_*` |
| `echo` | the first hit after an act of the player pays in full. Each later hit with no new act pays half the one before (§9.1) | `echo_free` 1, `echo_share` 0.5 |
| `firsts` | a way found ($0.15), a context such as mid-air or pinned ($0.30), a combination of two things ($0.15) | `discovery_*` |
| `records` | a new best in the record book pays for each doubling over the old best, at most $0.30 for one act | `RECORDS` |
| `attention` | 1 while the player gives input. After 20 s with no input, pay halves every 10 s. One input gives full pay back | `attention_*` |
| `factor` | the pay factor of the ramp: `(1 + 0.35)^L · (1 + 0.25·rank) · (1 + 0.003·stars)`, L the level of "Bigger pay" | `RAMP`, `UPGRADES` |

A stretch (peak over the tear limit, capped at 1.0) and a tear (per cm²) pay
by the same pattern, with the echo rule. A flight pays only a record or a
star, never by itself.

**Anti-exploit rules, each with a test.** A contact that lasts pays once (a
gap under 0.08 s joins it): holding Boop on a wall and a prop stuck inside Boop
pay once. A floor contact pays only after 0.12 s off the floor, so resting
pays nothing. A contact that repeats by itself decays to nothing (echo). An
idle fan stops paying when the player gives no input. One act gives at most
one run record (§10.7). Measured: 10 min with no input, $0.00.

## 3. The registry and the ladder

A shop entry is data in `SHOP`: price, category (`tool`, `toy`, `law`; later
`material`, `room`, `cosmetic`), icon and a one-line hint. A backend tool with
no entry gets the price of its tier. Every entry changes the physics or the
play; a look alone is never the only kind. A planned entry (`planned_id`) shows
on the ladder and cannot be bought until a backend offers it.

| $0 | 50 | 60 | 75 | 90 | 110 | 150 | 170 | 190 | 210 | 240 | 400 | 600 | **1,500** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| grab, poke, nail, ball, crate | bowling ball | bat | slow motion (law) | flip gravity (law) | zero gravity (law) | fan | sticky | vortex | soften ray | freeze ray | pulse | second buddy | **laws lab** (top prize, planned: set the laws by hand, `docs/LAWS.md`) |

Blade ($450) and heal ($300) have prices but the CPU stand-in does not offer
them. Upgrades (§10.3) sit on the same ladder: the next step is the cheapest
thing on sale, a tool or an upgrade.

A tap on a locked tool shows one message, in one place (the line under the
ramp strip): "Bowling ball costs $50. Throw a heavy bowling ball. You need
$7.37 more. Hit Boop to earn it." A second tap on the same tool, when the
money is there, buys it.

## 4. The save

A versioned JSON blob in `SCENE.economy.save`, kept by the client in
`localStorage` and given back after each `HELLO` (PROTOCOL.md §6.4). A load
never drops a field. `MIGRATIONS[n]` turns version n into n+1. Version 2 adds
the field `ramp` (upgrade levels, rank points, stars, goals, run bests, the
play log). A version-1 save loads with no loss: the ramp starts at rank 0,
and the stars that its records reach count as given, with no second pay
(test: `test_today_save_loads_with_no_loss`). The field `buddy` is the place
for Boop's own state (mood, memory), next to the money. Export and import as
text: `SQUISHY-SAVE-1 <base64>`; an export and an import give the same state
(test). A write that would lower the money earned first keeps the old save as
a backup, which the Save tab can load.

## 5. What a backend must provide

A method `force_report(out, events) -> ForceReport` on the backend. When it is
there, the economy uses it and the builder is not used. Per tick:

- per (body, party): impulse N·s, **true peak contact force** N, closing speed
  m/s of the touching parts, the contact point and normal, the body part;
- pushes from tools with no contact (fan, vortex, pulse) as samples with party
  0, with their real impulse;
- per body: mass kg, core speed, support and grab state, the largest stretch
  over the tear limit, **strain energy J**;
- tears: new surface area m².

For the ramp, three more things, each optional (PROTOCOL.md §9):

- `HELLO.limits`: `prop_speed_max_mps`, `body_speed_max_mps`,
  `prop_mass_max_kg` (and the limits of the Range's upgrades, §10.3). No
  upgrade passes them.
- `BOOSTS` and `set_boosts(dict)`: the boosts that the backend can apply. An
  upgrade is on sale only when its boost is in `BOOSTS`. The backend clamps
  each boost to its limits.
- `take_run_record() -> dict | None`: the record of a finished run (§10.7).

**Stand-in estimates** (the CPU stand-in has none of these, so the builder
derives them, and `ForceReport.estimated` names them): force is the impulse of
the tick over the tick time, a mean and not a peak. A floor or wall speed is
the smaller of the event's fastest-vertex speed and the body's core speed. A
prop's speed is bounded by its speed from positions plus the body's core
speed, and every speed is capped at 12 m/s. A push is a jump of at least
1.5 m/s in core speed, times a constant mass of 5.76 kg. The stretch is one
surface edge. All money constants that depend on these estimates are in one
block (§9.2) and must be set again on the GPU solver's numbers.

## 6. Hooks and notes

- **The mind hook.** `window.__squishyEconomy.onReward(cb)` gives each decoded
  reward to a listener, and `setBuddyState(obj)` keeps Boop's state in the
  save. `client/src/mind.js` does not use them yet.
- **A record as a replay (design only).** The command log (PROTOCOL.md §4)
  and the seed reproduce a session. A shared record is data: the backend
  version, the seed, the log from the last reset to the record tick, and the
  record value. The receiver replays it and checks that the value comes out
  the same. Never code.
- **The ramp is exact on replay.** `server/ramp.py` has no clock, no I/O and
  no chance. The same reward stream gives the same ranks, goals and stars.

## 7. Measured (CPU stand-in, scripted players)

See §10.10 for the gates of the ramp (version 1). The numbers of version 0
(60 s, before the ramp, `measure_economy.py --player varied|repeat|idle`):

| Player | 0–15 s | 0–60 s | last 15 s | first purchase |
|---|---|---|---|---|
| varied (fling, poke, ball, crate, then bowling ball) | $45.25 | $78.39 | $2.01 | bowling ball at 30 s |
| repeat (the same fling every 3 s) | $53.48 | $63.54 | $0.33 | (does not buy) |
| idle (no input) | $0.00 | $0.00 | $0.00 | — |

In version 0, most of the first 15 s was firsts, and after the firsts a
player earned a few dollars a minute. Version 1 makes firsts smaller and lets
the pay factor grow, so pay per minute rises with play (gate R2).

## 8. Questions for the owner's taste: decided by the build

Each answer below is "decided by the build, the owner can change it". Each
names the data that changes it.

1. **Does kindness pay?** Decided: not yet in money. The place is ready: the
   field `buddy` in the save and the `onReward` hook. A bond meter that grows
   with care (holding, playing catch) is option (b) of version 0. It needs the
   mind (`client/src/mind.js`) first. Money for gentle acts would pay a hold
   that does nothing, against the idle rule.
2. **The pace.** Decided by gates R1 and R2 (§10.10): the first reward in
   under 5 s, the first unlock in under 60 s, something new at least every
   2 min, pay per minute that grows. Data: `RAMP`, `UPGRADES`, prices in `SHOP`.
3. **The unit of money.** Decided: "$". It reads at once, with no word to
   learn. Data: `currency` in the scene payload.
4. **Pops.** Decided: every paid hit has a pop with words, not newtons. The
   pop grows in size and colour with the hit size (Bump, Hit, Good hit, Hard
   hit, Big hit, Huge hit, Massive hit, Mega hit), and its sound rises in
   pitch. A stretch says "Stretch", "Big stretch" or "Huge stretch", not a
   percent. A setting to turn pops off belongs to the Settings panel (another
   branch owns it). Data: `HIT_SIZES` in `server/ramp.py`.
5. **The idle rule.** Decided: kept (20 s of grace, then pay halves every
   10 s). It stops a fan or a bounce loop from paying with no player, and one
   input brings full pay back. Data: `attention_*` in `TUNING`.
6. **The top prize.** Decided: the laws lab stays at $1,500 as the last tool.
   After it, "Bigger pay" has no top level, so money keeps its use.
7. **A face that the player draws.** Decided: later, as a cosmetic entry
   (never a photo of a real person). Not in version 1.
8. **Challenges.** Decided: they became the record book with stars (§10.5)
   and goals (§10.6). Three goals show at one time, so the screen stays calm.
   All records show from the start in the Record book tab.

## 9. Fair pay

### 9.1 The same play pays the same in each room

A small room paid more because Boop bounces more after one fling. The echo
rule fixes it. An act is a press, a release or a command of the player
(`core.act_seq`). The first hit after an act pays in full. Each later hit with
no new act pays half the one before, finds no new way and does not grow a
combo. Stretches follow the same rule. Gate R4 (§10.10) measures three rooms:
the phone room (1.3 m wide), the default room and the wide room (2.4 m).

### 9.2 One calibration block

All money numbers that depend on the scale of force are in `CALIBRATION`
(`server/economy.py`): the reference force (`force_ref_n`) and impulse
(`impulse_ref_ns`), the floors, the speed cap, the squeeze force, the push
threshold and the body mass. The base pay, the hit sizes, the book tiers, the
rank points and the goal "size" read it. Nothing else changes when a backend
changes.

### 9.3 Calibration procedure (a new backend, such as the GPU solver)

1. Run the calibration table on the backend:
   `python tests/server/measure_economy.py --table --backend package.module:Class --seconds 600`.
   It runs four scripted players (varied, charged bowling, repeat,
   progressor) and prints, per player: the force and impulse of the paid hits
   (10th, 50th, 90th percentile and the top), the pay per minute, and the time
   to each purchase.
2. Set `force_ref_n` to about the 80th percentile of the force of paid hits of
   the varied player, and `impulse_ref_ns` to about the 70th percentile of
   their impulse. Set the floors under the 10th percentile.
3. Run the table again. The pay per minute of the varied player must be within
   20 % of the stand-in's (§10.10). If not, change `base_dollars` only.
4. Run the gates: `python tests/server/ramp_gates.py run --player progressor --minutes 30 --out p.json`
   and `python tests/server/ramp_gates.py report p.json`. Each gate of §10.10
   must pass.
5. Compare with real play: export a save from the Save tab and run
   `python tests/server/read_play_log.py save.txt`. It prints the same columns
   (pay per minute, hits, purchases, rank).

### 9.4 The play log

The save keeps one line for each minute of active play (at most 720 lines):
the minute, the pay in that minute, the paid hits, the purchases and the rank.
It holds nothing about the player. It goes out with the Save tab text.

## 10. The ramp

### 10.1 Three time scales

| Scale | What the player sees | What moves it |
|---|---|---|
| Seconds | a pop on each hit, its size and pitch rising with force; the bar of the next step moves with each hit | each paid hit |
| Minutes | a purchase (a tool or an upgrade) every 20 s to 4 min; a goal done; a star in the record book | money, goals, records |
| Sessions | the rank, with +25 % on all pay for each rank, for good; "Bigger pay" with no top; book tiers with no end | push points, money |

### 10.2 Always the next two steps on the screen

The ramp strip at the top left shows, with no tap:

1. **Next**: the cheapest thing on sale, its price, "$9.75 to go" and a bar.
   When the money is there: "Buy now: … Tap to buy". The first tap asks, the
   second tap buys.
2. **Then**: the step after it, with its price and a bar.
3. **Goal**: the first goal, its count ("1 of 4") and its prize, with a bar.
4. **Rank**: the rank, its bonus on all pay and a bar to the next rank.

A tap on a row opens its tab of the side panel (Shop, Goals, Record book,
Ways, Save). The panel sits at the side, away from Boop, and has a Close
button. A scroll sign shows when the list goes on. A bought upgrade shows
its level; a locked one shows a lock and its price.

### 10.3 Upgrades and the backend's limits

Upgrades are data in `UPGRADES` (`server/ramp.py`). Price of level L:
`price · growth^L`. Each level adds `step` to its effect.

| Upgrade | Price | Growth | Top | Effect each level | Boost (backend) | Limit (`HELLO.limits`) |
|---|---|---|---|---|---|---|
| Bigger pay | $50 | 1.45 | none | all pay ×1.35 | (economy) | — |
| Quick charge | $55 | 1.9 | 6 | full power with 11 % less pull (slingshot) or 0.1 s less hold | `charge_ramp_s` | — |
| Heavier toys | $80 | 1.75 | 8 | ball, crate, bowling ball +20 % mass | `prop_mass_scale` | `prop_mass_max_kg` |
| Faster throws | $120 | 1.75 | 8 | thrown toys +12 % speed | `prop_speed_scale` | `prop_speed_max_mps` |
| Strong arm | $160 | 1.8 | 5 | a thrown Boop +10 % speed | `fling_scale` | `body_speed_max_mps` |
| Longer combos | $200 | 1.85 | 6 | the combo window +0.1 s | (economy) | — |

A physical upgrade is on sale only when the backend lists its boost in
`BOOSTS`. The backend clamps each boost, so a toy never passes
`prop_speed_max_mps` or `prop_mass_max_kg`, and Boop never passes
`body_speed_max_mps`. The shop says the limit in words: "Never faster than
32 m/s."

**Places for the Range's physics upgrades.** The Range session owns this list
and its names. The rows below are places, with first prices for the
calibration tool. Each is off sale until a backend lists its boost and its
limit.

| Upgrade | Price | Growth | Top | Effect each level | Boost | Limit |
|---|---|---|---|---|---|---|
| Springier Boop | $150 | 1.8 | 6 | +10 % bounce | `spring_scale` | `spring_scale_max` |
| Longer pull | $180 | 1.8 | 6 | the slingshot pulls +10 % | `pull_scale` | `pull_scale_max` |
| Lower gravity | $250 | 1.9 | 6 | gravity −5 % | `gravity_scale` | `gravity_scale_min` |
| Thinner air | $220 | 1.85 | 6 | drag −10 % | `drag_scale` | `drag_scale_min` |
| Ice floor | $300 | 1.9 | 5 | floor friction −15 % | `floor_friction_scale` | `floor_friction_scale_min` |

### 10.4 Ranks

Push points are the impulse of paid hits in units of `impulse_ref_ns`, times
the hit's weight (attention × echo), plus the push points of runs (§10.7). Rank r needs
`60 · r^1.75` points in total. Each rank adds +25 % on all pay, for good, and
pays a prize of `$0.50 · r · factor`. A rank up shows a short cheer line in the
strip and a rising tone. The camera does not move. Ranks have no top and no
titles: a number and a bar need no words to learn.

### 10.5 The record book and stars

Each record has tiers (`BOOK`). Two kinds:

- **Bests**: the hardest hit, the fastest hit, the biggest push, the most push
  in 3 s and in 10 s, the longest combo, hits before Boop lands, time in the
  air, the biggest stretch, the most hits and the most different hits in one
  minute, the best minute of pay. Force, speed and push tiers are multiples of
  the calibration (`force_ref_n`, `speed_cap_ms`, `impulse_ref_ns`), so they
  move with it. The best minute of pay has tiers with no end (×2.5 each).
- **Lifetime totals**: paid hits in all (100, 250, 500, 1,000 …), ways found
  in all (10, 25, 50, 100 …) and goals done in all (10, 25, 50 …), on the
  1-2.5-5 scale with no end.

Bests stop growing after the first minutes of play, because a player soon
hits as hard as the tools allow. The first tier of a best needs more than the
first few hits, and the lifetime totals keep stars coming at the scale of
minutes and sessions. Measured before this rule: 37 of 40 stars came in the
first minute. Each tier reached is a star: it pays once ($0.15 · factor) and
adds +0.3 % to all pay, for good. A new star shows "A star in your record
book! +$0.26" in the strip. Stars that come together share one pop ("+$0.90
3 new stars").

### 10.6 Goals

Three goals show at one time, one in each slot:

- **try**: the thing the player used least ("Hit Boop with the bat 6 times").
  It pulls the player to new physics.
- **skill**: a feat of play ("Make a combo of 4 hits", "Hit Boop in mid-air
  4 times").
- **long**: a bigger count ("Make 40 paid hits").

A fourth slot, **run**, shows when a mode reports runs (§10.7). A goal pays
`$1 · (1 + 0.15 · goals done) · factor`, so later goals pay more. When a
goal is done, the next goal of that family needs a little more (`step`), up to
its top. A goal that counts things also needs more with all goals done:
`× (1 + 0.08 · goals done)`, at most ×3. So goals do not come in a flood in
the first minutes, and later goals are worth the wait. The pick is exact: the
same play gives the same goals.

### 10.7 Runs: the Range as the main line

A mode such as the Range ends each run with one record of named measures:

    {"mode": "range", "measures": {"distance_m": 31.4, "max_height_m": 4.2,
     "top_speed_mps": 14.0, "air_time_s": 3.1, "bounces": 4, "peak_force_n": 2400}}

The backend gives it from `take_run_record()`. The economy reads any measure
name of `[a-z0-9_]` with no code for each measure. The unit comes from the
record (`[31.4, "m"]` or `{"value": 31.4, "unit": "m"}`) or from the end of the
name (`_m` m, `_s` s, `_mps` m/s, `_n` N, `_ns` N·s, `_kg` kg). Each measure:

- has a record book entry ("Farthest flight", key `range.distance_m`) with
  stars on a 1-2.5-5 scale from its first value, with no end: 10, 25, 50, 100,
  250, 500, 1,000 m and on;
- gives a goal in the run slot: the next star ("Farthest flight: reach 25 m");
- pays: `$2 · Σ weight · min(1000, value / first)^0.75 · factor`, and adds
  push points by the same sum.

One act gives at most one paid run, so a run that repeats by itself pays
nothing. Sandbox pays nothing and records nothing. The room stays the
workshop: force still pays there, and the upgrades bought there carry to the
Range. The Range can become the main line of the ramp with no rewrite: its
measures, goals and upgrades are rows of data.

### 10.8 Tools

- `tests/server/ramp_gates.py run --player progressor|varied|idle --minutes N --room W,H --seed S --out trace.json`:
  a scripted player on the CPU stand-in. The progressor buys the next step as
  soon as it can, and works on a goal every second act. The trace has the pay
  per minute, each new thing, each purchase and checks of the HUD model (two
  next steps shown, a goal shown, no number past its short form, no NaN).
- `tests/server/ramp_gates.py report trace.json ...`: the numbers of gates R1
  to R5.
- `tests/server/measure_economy.py --table`: the calibration table (§9.3).
- `tests/server/read_play_log.py save.txt`: the play log of a real session
  (§9.4).
- `tests/tools_mac/jobs/ramp_hud.cjs`: the HUD in a browser at 390×844,
  844×390 and 1280×720 (touch targets, bars, console errors, the camera, the
  screenshots).

### 10.9 Places for what comes next (not built)

Each place shows only when the backend offers what it needs (`PLANNED_BOOK`,
`needs`). Until then it is not on the screen.

| Coming feature | Place in the ramp |
|---|---|
| "Limbs break off" switch | book entry "Limbs broken off at once" (needs `tearing`); tears already pay per cm² |
| Throw with direction and force | the charged throw pays by force today; "Quick charge" and "Faster throws" are its upgrades |
| Poke or bat with direction and force | the same hit pay; a "hit from above" counts as a context ("from" goals) |
| Nails that hang Boop | book entry "Nails holding Boop up" (needs the measure `nails_hang`), with a star at 4 nails |
| Longest stretch | book entry "Longest stretch" (needs the measure `stretch_m`) |
| Fastest slingshot | book entry "Fastest slingshot" (needs the measure `sling_ms`) |
| The Range | runs (§10.7) and the upgrade places (§10.3) |

### 10.10 Gates and measured numbers

Measured on 2026-12-07 with the CPU stand-in, tuning h1 (commit f5b5570),
scripted progressor (buys the next step at once, works on a goal every second
act), seeds 8 and 9, 30 min each. Tools: §10.8.

| Gate | Result |
|---|---|
| R1 new things | passed: median gap 3.8 s and 3.1 s in the first 10 min (≤ 45), longest 68.1 s and 64.9 s in 30 min (≤ 120) |
| R1 first two minutes | passed: first reward 0.22 s after the first input (≤ 5), first unlock at 20.0 s and 27.1 s (≤ 60), the next two steps shown in all 361 samples |
| R2 pay rises | passed: minute 20 pays 7.94 and 5.28 times minute 2 (≥ 3) |
| R2 next step 20 s to 4 min away | failed by one gap: 44 of 45 gaps inside (one of 19.0 s), and 43 of 43 |
| R3 2 h | not measured (the run was stopped when the owner asked for focus on the loop) |
| R4 rooms (1.3 × 1.8, 1.8 × 1.5, 2.4 × 1.5 m) | progressor 10 min passed (2.6 % from the mean); progressor 1 min failed (5.3 %); varied 1 min failed (11.9 %); varied 10 min failed (13.6 %). Cause: a drag throw in the narrow room is shorter, so Boop flies slower. Fix to decide: scale the drag throw with the room width (a change of feel on the phone) |
| R5 fair and kind | passed: 10 min idle $0.00; Sandbox $0.00; each anti-exploit test passes |
| R6 save | passed: today's save loads with no loss (test); export then import gives the same state (test) |
| R7 screen | passed on the final build (ramp-hud4): no touch target under 44 px at 390 × 844 and 844 × 390, bars as at the base (140, 85, 120 px), no console error, the camera unchanged |
| R8 suites | passed: `pytest tests/server` 150 passed, 1 skipped (soak deselected); `node --test tests/e2e/*.mjs` 147 of 148, the one failure is the known codec test. Under heavy CPU load the replay tests can fail on the base commit too (work log) |
| R9 screenshots | `out/ramp_shots/` (not in git), from ramp-hud4 |

The first 3 minutes (seed 8): a stretch star at 1.6 s, the first goal at
2.1 s, rank 1 at 19 s, the bowling ball at 20 s, a goal every 10 to 20 s,
Bigger pay at 57 s, Quick charge at 88 s, the bat at 128 s. Pay per minute:
$109, $93, $70, $96, $108, then $739 in minute 20 and $1,817 in minute 30.

### 10.11 Why there is no start-again loop

A prestige loop (give up all for a bigger multiplier) takes upgrades away.
The rule "nothing bought is ever lost" forbids it. The parts with no end are
"Bigger pay", ranks, book tiers with no end, run stars with no end and goals
whose need grows.

### 10.12 Big numbers

Money shows as "$12.34" under $1,000, "$1,234" under $10,000, then in short
form: $12.3k, $4.5M, $1.2B, $3.4T, then 1.2e15. `short_number`
(`server/ramp.py`) and `shortNumber` (`client/src/economy.js`) agree (test).
The balance field of a reward holds at most 0xFFFFFFFF cents; above it the
client adds the amounts (PROTOCOL.md §9).

## 11. The Range

The owner's words (2026-12-06): "a steady side scroll that is smooth and moves
as boop travels in the world/level ... I want this to be fun and realistic".
The Range is a play mode beside the sandbox. The sandbox does not change.
Code: `server/range_world.py` (physics), `server/range_progress.py`
(progression data and pay), `client/src/range_mode.js`,
`client/src/range_gesture.js`, `client/src/range_camera.js`,
`client/src/range_view.js`. Wire: `docs/PROTOCOL.md` §10. Design, model and
numbers: `docs/worklog/opus-range.md`.

### 11.1 The loop

1. One button ("The Range") opens the right wall of the room onto a long lane.
2. In the room: press Boop, pull back, let go (a slingshot). While the finger
   pulls, the band, an arrow, the arc and the speed in m/s show. A better
   Sling is a longer, thicker band: the full pull is farther back on the
   screen. At the release the band pushes Boop's back, so the back leaves
   faster than the front: the body squashes along the launch line and springs
   out into a stretch (the centre of mass leaves at exactly the launch speed).
   The run starts at the launch. The camera keeps Boop at 35 % from the left and the
   world scrolls; it moves back as Boop climbs, so Boop and the ground are
   always in view. Signs stand at 10, 25, 50, 100, 150, 250, 400, 600 and
   1000 m, and an orange line and flag at the player's best. Passing it makes
   the line pulse, with no words. (Any toy still works: a hand fling out of the
   wall also starts a run.)
3. In the air, one finger (or Space): hold and Boop spreads its arms and
   legs and glides on the skin between them (like a flying squirrel). It
   climbs while it is fast and then sails down slowly. Let go and Boop tucks
   into a ball and dives: less drag, a harder hit, and it rolls on after the
   landing. The pose comes from Boop's own body. (Slice 2: once puffs are
   open, a tap under 0.25 s is a puff, and a press becomes a hold only after
   0.25 s, so a tap never tucks or spreads. A tap with a second finger during
   a hold is a puff too. While puffs are closed, a press spreads at once.)
4. Bounces, skips and slides on the real stand-in contact. A wall across the
   lane stops Boop (§11.3). Placed objects change the flight: a fan lifts a
   spread Boop (not a tucked one), a bouncer throws it back up.
5. When Boop is slow (under 1.5 m/s on the ground for 0.25 s), or at "End
   run": the run card (§11.3). There is no long roll to a stop: from the stop
   of a run to the next launch is 3 s or less. "Again" puts Boop back in the
   room in one tap, always at the same place. A run under 2 m is no run: no
   card, Boop goes back at once. A run also ends when Boop gains less than
   0.5 m in 2.5 s under 3 m/s on the ground, or in 1 s after a hit on a wall
   that stands, so a run never drags on.

### 11.1a The kit in real units

Each level of the kit (§11.3) is one real quantity of the model, so the
player feels the physics, not a bonus:

| Kit | Real quantity | Level 0 | Top |
|---|---|---|---|
| Sling | the band's exit speed at full pull, its full stretch L and its force F = m v² / L; steps of 2 m/s (no 28 m/s) | 12 m/s, L 0.5 m (1.7 kN) | 40 m/s, L 1.0 m (9.2 kN), the speed limit of the stand-in |
| Skin | the glide skin's area; its lift to drag grows with it (5 + 12.5 per m² over 0.18 m²); the lift stops at 1.3 times Boop's weight | 0.18 m², 5 | 0.33 m², 6.9 (slice 1) |
| Bounce | a sprung lane: the share of a hit's lost speed that it gives back (friction drops by the same share); steps of 20 % | 0 % | 80 % |
| Puffs (slice 2, closed) | puffs in each flight | 1 | 4 |
| Puff power (slice 2, closed) | the speed that one puff adds along the flight | 4 m/s | 12 m/s |
| Fill (slice 2, closed) | Boop's mass (a switch, not a level). The band and the air push the same, so a heavy Boop flies lower and hits harder | air ×1.0 | water ×1.6 |

The puff and the water fill are built and tested, but they stay closed in
slice 1: they come back when Boop's body shows them (docs/MVP.md).

The measures are one record of name and value pairs. The client gives it to
other modules through `window.__squishyRange.onRunEnd(cb)`, and the wire has it
in `SCENE.range.last_run` (PROTOCOL §10.4). The Range world pays nothing by
itself: the economy pays a run with `server/range_progress.py`. Settings has a
test group "Range kit (test)" that sets the kit with no money.

### 11.2 Upgrade ideas (for the economy)

Each idea changes one real number of the model, so the player feels the
physics, not a bonus. The economy owner picks the prices and the order.

| Idea | What changes | What the player feels |
|---|---|---|
| Springier material | restitution and stiffness of Boop (a Rubber-like skin for the Range) | higher, longer bounces; more distance after the first landing |
| Longer pull | the hand's release speed cap (15 m/s today; the Range keeps shape to 45 m/s) | distance grows about with the square of the launch speed |
| Lower gravity | `g` on the Range only (for example 0.6 g) | longer arcs, more air time, the fan lifts more |
| Thinner air | air density `rho` (1.225 kg/m³ at sea level; 0.9 at 3 km) | less drag: a tucked Boop flies farther |
| Ice floor | floor friction on the lane | Boop slides far after the landing |
| Bigger membrane | `GLIDE_AREA_M2` (0.18 m² today, a wing suit's loading) and its lift to drag | longer glides at lower speed |
| More objects | `max_objects` and the object kinds (a ramp, a long fan) | build a course |
| Launch pad | a spring pad in the room that the player charges | strong launches without a fast flick |

### 11.3 The progression (slice 1: the first ten minutes)

The goal of the first ten minutes: each buy makes the next run visibly
better on Boop's body (a longer flight or a harder hit), and the player
always has a next buy that is 3 runs away or less. The Range is the one
wallet and all progress: a new player starts with $0 and earns only by runs
(the play room pays nothing). The data is in `server/range_progress.py`
(walls, pay, kit, fills). New steps are new rows there, not new code. The
plan of record is `docs/MVP.md`.

**Walls.** Three walls stand across the lane in slice 1, at 25, 60 and
100 m. Each wall carries its meter on its face: its name and need in small
figures, and the best hit so far as a bar. One hit at or over the need
breaks it. A broken wall stays broken, leaves soft pieces on the lane (no
physics) and opens the next part of the lane. A hit under the need stops
Boop, still pays, and moves the bar. Each first break pays a prize:

| Wall | Prize | Gives |
|---|---|---|
| 1 (25 m) | $20 | the skip: a flat landing on Rubber at speed sends Boop on; the first Bounce level free. The flight pill shows "Land flat to skip" for 3 runs. |
| 2 (60 m) | $60 | the next zone (its meters pay more) |
| 3 (100 m) | $150 | the open lane past 100 m |

Slice 2 adds the rows that are built and closed now: the puff (a tap in the
air pushes Boop along its flight) and the water fill (Boop 1.6 times
heavier), each one when the body shows it, walls past 100 m, and skins over
0.33 m² (with a pilot that tucks before the landing; the plain player flew no
farther with them).

**The force of a hit** is its impulse into the wall in the first 0.1 s of the
contact, over a standard contact time of 1/30 s (Boop's own squash lasts 2 to
3 ticks): the mean force of the hit. It is m × Δv, so a faster or heavier Boop
always hits harder, and two like hits give like forces. (The largest impulse
of one tick, the room's peak force, varies by ±50 % between like hits on a
soft body.)

**The need of a wall** comes from measured hits, not from a guess: need =
1.1 × the median force of the expected kit in a tuck dive. The expected kit
is the plain player's kit one buy before the wall should fall, so the next
Sling breaks it. `tests/server/measure_range_walls.py` flies that kit into
the wall at three angles with the same flight rule as the scripted player
and prints the need.

**Pay.** A run pays its meters by zone: zone 1 is from the launch to wall 1,
and each zone after a wall pays 1.5 times the zone before it ($0.50 a meter
in zone 1). So pay grows because the flight grows. A wall hit pays with the
room's force formula, and a first break pays the wall's prize. There is no
multiplier and no feat. The run also goes into the room's book, goals and
stars, but they pay nothing on the Range: the Range carries all pay.

**Kit.** Three ladders of tiers in slice 1, each tier one real value and one
price (§11.1a): Sling, Skin and Bounce. Each tier costs about 2.5 to 3 runs of
the pay where the plain player buys it: about $12 a run in zone 1, $25 to $42
in zone 2, $60 to $84 in zone 3 and $270 past wall 3. After a run that hit a
standing wall, the card's one tap offers the Sling first: a wider skin or a
livelier lane does not make that hit harder. The room sells nothing. (The plan says
that a Range buy also acts in the play room: a stronger sling, the skin, the
bounce. That is not built in slice 1.)

**The run card** has three items only: the distance, big, with the best (or
"New best!"); the pay that counts up and the wallet, with the next buy as
ONE tap (the cheapest next tier, "$P · tap to buy" or "$P · N runs"); and
"Again", always at the same place. A short landscape screen gets a compact
card. There are no pay lines and no shop of columns.

**In flight** the play space belongs to Boop and the physics: no text and no
numbers pop up over it. Fixed places at the edge show only the distance, big,
and the next wall ("Wall 2: 60 m, 3.8 kN"). Passing the best line makes the
line pulse, with no words. A wall carries its own meter on its face; a hit
moves the bar at once, and a break is the wall breaking into soft pieces,
with no banner. Money and "new best" wait for the run card. The room's goal
list, money pops and first-play hints are hidden while the Range is on.

**The test that decides** is `tests/server/range_new_player.py`: a scripted
new player plays ten minutes of game time with a plain rule. It launches at
a full pull, glides from the top of the arc, tucks when a tucked dive reaches
the next wall, uses Rubber after wall 1, and buys the cheapest next tier
when the money is there. Time counts the flight and fixed times for the aim
(1.5 s), the card (1 s) and each buy (2 s). The targets (docs/MVP.md): the
next buy is never more than 3 runs away, each buy shows on the next run (a
longer flight, a harder hit on the same wall, or a break), and 3 walls break
in about 10 minutes. When the curve is off, change the data, not the code.
The measured curves are in `docs/worklog/opus-range.md`.

**Later rows** (room is left for them, none is built): walls at 160, 220,
380, 600, 900, 1,300 and 2,000 m; feats (firsts that the physics judges); a long
sling and a self-sling; helium (×0.7) and sand (×2.5) fills; a jelly pad and
a vent to build; prices for build slots; trials; a fresh range; the end.
