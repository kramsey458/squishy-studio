# The game: force pays (version 0)

> **The play room pays no money (the owner's decision, 2026-12-07; `docs/MVP.md`).**
> The room has no pay, pops, motes, money pill, ranks, goals, stars or shop, and
> every tool, prop and material is open from the start. `ServerCore` holds no
> economy. `server/economy.py` stays as a library. The Range has the one wallet
> (`server/range_wallet.py`, section 9 below), and the quiet money parts on the
> page (count-up pill, side log) are in `client/src/range_money.js`, and the payout's motes are in
> `client/src/range_payout.js`. The room's client files
> `client/src/economy.js` and `client/src/economy_hud.js` are gone. The rest of
> this page is the record of version 0.

The owner's words (2026-12-06): money "for the amount of physical
force/newtons applied to Boop", so that the player explores the soft body
physics. A fist is one example of a tool, not a core part. This document is
the architecture of version 0. Code: `server/economy.py` (pure, no I/O),
`client/src/economy.js` (view model), `client/src/economy_hud.js` (screen).
Wire: `docs/PROTOCOL.md` §6. Tests: `tests/server/test_economy.py`,
`tests/e2e/test_economy.mjs`. Measurement: `tests/server/measure_economy.py`.

## 1. The loop

Do something to Boop → the solver measures what Boop's body received → money
→ buy one more way to apply force (a tool, a toy or a law of physics) → new
ways to find. Optional challenges sit beside the loop. Rules that do not
change:

- The reward comes from the physics, never from the tool. The force report
  (`ForceReport`) has no tool field. A test registers a fake tool
  (`test_hammer`) that no reward code knows, buys it with the `buy` command,
  and earns money with it.
- No timers, no forced waits, no pay walls, no ads, no chance on a purchase.
  The economy runs inside the server core, so the web preview plays offline.
  A bought thing is never taken away (an import joins the owned lists).
- Sandbox unlocks everything and pays nothing. Nothing is recorded there.
- The view never moves for money: no camera motion, no full-screen flash.
  A reward is a small pop at the impact point ("+$1.20 · 3.4 kN").

## 2. The reward function

One hit is the contact of one body with one party (a wall, the floor, a prop,
another body, or a push with no party), summed over 0.1 s. It pays once:

    pay = [ b·(F / 1 kN)^0.75 · fresh · combo · air  +  firsts  +  min(records, $2) ] · attention

| Term | Meaning | Data (`TUNING`) |
|---|---|---|
| `b·(F/1 kN)^0.75` | base: grows slower than force, so a big hit pays more but not linearly | `base_dollars_per_kn` 1.5, `force_exponent` 0.75, floors 50 N and 0.6 m/s |
| `fresh` | `exp(−Σ w·n)`: n counts earlier acts at 3 likeness levels (same party; same party and part; same party, part, direction and context). n halves every 90 s of game time | weights 0.08 / 0.20 / 0.50 |
| `combo` | hits less than 0.6 s apart: +0.1 each, at most ×1.5. A landing on the floor is not part of a combo | `combo_*` |
| `air` | flight before the hit: 1 + 0.5 per second, at most 2 s | `air_*` |
| `firsts` | a way found ($1), a context such as mid-air or pinned ($2), a combination of two things such as "A ball while pinned" ($1), a challenge ($2, one per measure in one act) | `discovery_*` |
| `records` | each record pays $1 to $3 for each doubling over the old record, at most $2 for one act | `RECORDS` |
| `attention` | 1 while the player gives input. After 20 s with no input, pay halves every 10 s. One input gives full pay back | `attention_*` |

A stretch (peak over the tear limit, capped at 1.0) and a tear (per cm²) pay
by the same pattern. A flight pays only a record or a challenge, never by
itself.

**Anti-exploit rules, each with a test.** A contact that lasts pays once (a
gap under 0.08 s joins it): holding Boop on a wall and a prop stuck inside Boop
pay once. A floor contact pays only after 0.12 s off the floor, so resting
pays nothing. A contact that repeats by itself decays to nothing. An idle fan
stops paying when the player gives no input. A player who does nothing earns
$0 (measured: 60 s, $0.00).

## 3. The registry and the ladder

A shop entry is data in `SHOP`: price, category (`tool`, `toy`, `law`; later
`material`, `room`, `cosmetic`), icon and a one-line hint. A backend tool with
no entry gets the price of its tier. Every entry changes the physics or the
play; a look alone is never the only kind. A planned entry (`planned_id`) shows
on the ladder and cannot be bought until a backend offers it. The next thing to
buy and its price are always on screen.

| $0 | 40 | 60 | 75 | 90 | 110 | 150 | 170 | 190 | 210 | 240 | 400 | 600 | **1,500** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| grab, poke, nail, ball, crate | bowling ball | bat | slow motion (law) | flip gravity (law) | zero gravity (law) | fan | sticky | vortex | soften ray | freeze ray | pulse | second buddy | **laws lab** (top prize, planned: set the laws by hand, `docs/LAWS.md`) |

Blade ($450) and heal ($300) have prices but the CPU stand-in does not offer
them. After the shop is empty, records, ways found (106 today, more with each
new prop kind) and the 23 challenges keep their meaning and still pay.

**Challenges** (`FEATS`) are optional goals that the measured physics judges:
"A hit over 5 kN", "Three hits before landing", "Put 300 N·s into Boop in 3 s",
"Keep Boop off the ground for 2 s". All are shown from the start. None is
forced, none has a time limit on play, each pays once.

## 4. The save

A versioned JSON blob in `SCENE.economy.save`, kept by the client in
`localStorage` and given back after each `HELLO` (PROTOCOL.md §6.4). A load
never drops a field. `MIGRATIONS[n]` turns version n into n+1, and a test
checks that a version-1 save loads with no loss in a version 2. The field
`buddy` is the place for Boop's own state (mood, memory), next to the money.
Export and import as text: `SQUISHY-SAVE-1 <base64>`. A write that would lower
the money earned first keeps the old save as a backup, which the Save tab can
load.

## 5. What the GPU solver must provide

A method `force_report(out, events) -> ForceReport` on the backend. When it is
there, the economy uses it and the builder is not used. Per tick:

- per (body, party): impulse N·s, **true peak contact force** N, closing speed
  m/s of the touching parts, the contact point and normal, the body part;
- pushes from tools with no contact (fan, vortex, pulse) as samples with party
  0, with their real impulse;
- per body: mass kg, core speed, support and grab state, the largest stretch
  over the tear limit, **strain energy J**;
- tears: new surface area m².

**Stand-in estimates** (the CPU stand-in has none of these, so the builder
derives them, and `ForceReport.estimated` names them): force is the impulse of
the tick over the tick time, a mean and not a peak. A floor or wall speed is
the smaller of the event's fastest-vertex speed and the body's core speed. A
prop's speed is bounded by its speed from positions plus the body's core
speed, and every speed is capped at 12 m/s. A push is a jump of at least
1.5 m/s in core speed, times a constant mass of 5.76 kg. The stretch is one
surface edge. The stand-in's impulses run high (a fling: about 88 N·s, more
than 5.76 kg at 12 m/s). All money constants were tuned on these estimates
and must be tuned again on the GPU solver's numbers.

## 6. Hooks and notes

- **The mind hook.** `window.__squishyEconomy.onReward(cb)` gives each decoded
  reward to a listener, and `setBuddyState(obj)` keeps Boop's state in the
  save. `client/src/mind.js` does not use them yet.
- **A record as a replay (design only).** The command log (PROTOCOL.md §4)
  and the seed reproduce a session. A shared record is data: the backend
  version, the seed, the log from the last reset to the record tick, and the
  record value. The receiver replays it and checks that the value comes out
  the same. Never code.

## 7. Measured (CPU stand-in, scripted players, 60 s)

`python tests/server/measure_economy.py --player varied|repeat|idle`, on
2026-12-06 with the stand-in as it was then (other sessions change its body
code, and the numbers move with it):

| Player | 0–15 s | 0–60 s | last 15 s | first purchase |
|---|---|---|---|---|
| varied (fling, poke, ball, crate, then bowling ball) | $45.25 | $78.39 | $2.01 | bowling ball at 30 s |
| repeat (the same fling every 3 s) | $53.48 | $63.54 | $0.33 | (does not buy) |
| idle (no input) | $0.00 | $0.00 | $0.00 | — |

Most of the first 15 s is firsts: any first flings find new ways. After that,
pay comes from variety. The pace after the first minutes is a taste question
(§8, question 2).

## 8. Open questions for the owner's taste

1. **Does kindness pay?** The origin study: Boop's mood was the strongest
   reason to come back, care (holding, tickling, playing catch) paid in the
   first game, and kind and cruel play both paid there (3 videos). Options:
   (a) money for gentle acts too, (b) a second meter, a bond, that grows with
   care and is kept in `buddy`, (c) neither. The hooks leave all three open.
2. The pace. The first unlock ($40) now comes after about 30 s of active play.
   After the firsts are found, a player earns a few dollars a minute unless
   they vary what they do. Faster, or slower?
3. The unit of money: "$", or a made-up unit?
4. Pops: the force on every pop, or only on big hits? Can the player turn them off?
5. The idle rule: 20 s of grace, then pay halves every 10 s. Kinder or stricter?
6. The top prize: the laws lab at $1,500. Its price and what it lets the player set.
7. A face that the player draws, as a cosmetic entry (never a photo of a real person)?
8. Challenges: all shown from the start (now), or opened one at a time?

## 9. The Range

The design of record is `docs/RANGE.md`: six hand-made stages in sequence,
two launchers, three pieces of gear, a pay table and three proofs. It replaces
the earlier lane for distance (walls at 30, 60 and 100 m, glide skins, a sprung
lane, puffs and the water fill). That record stays in
`docs/worklog/opus-range.md` sections 1 to 11 and in the git history.

### 9.1 Where the parts are

| Part | File |
|---|---|
| Stages, launchers, gear, limits, the proof launches of each stage | `server/range_levels.py` |
| Rig physics: pieces, launch, goals, crush, tear, the result | `server/range_world.py`, `server/range_pieces.py` |
| Pay table, the ten buys, run pay, the card's offers | `server/range_progress.py` |
| The wallet: money, pay of each run, buys, the save | `server/range_wallet.py` |
| The page: the money pill and the side log | `client/src/range_money.js` |
| The page: the payout as motes from the places that earned the pay | `client/src/range_payout.js` |
| The page: frames, camera, aim, card (pure, with tests) | `client/src/range_logic.js` |
| The page: the flow and the input | `client/src/range_mode.js` |
| The page: rigs, launchers, gear on Boop, warmth, ghost | `client/src/range_view.js` |
| The page: the few sounds | `client/src/range_sound.js` |
| Wire | `docs/PROTOCOL.md` section 10 |
| Proof 1 (by script) | `tests/server/range_proof.py` |
| Fast tests | `tests/server/test_range.py`, `tests/e2e/test_range_logic.mjs`, `tests/e2e/test_range_money.mjs` |
| Proof 2 (the page, automated) | `tests/e2e/range_page_proof.py`; the frame rate on a GPU: `tests/e2e/range_fps_mac.cjs` (the Mac lab) |
| Proof 3 (the recording with sound) | `tests/e2e/range_record.py` |

### 9.2 Measures

A part's crush is its elastic energy per kg (the mean of 3 ticks) plus half the
square of the speed that contacts took from Boop through that part over 3 ticks
(the contact impulse on the part over Boop's mass). The launcher's plate and a
pad's kick on the whole body are no hit. A part's tear is the stretch of a limb
held for 2 ticks. A part that passes its limit (times its gear factor) gives:
the head, the chest or the hips knock Boop out, an arm or a leg pops. A barrier
breaks in the substep where its windowed impulse (0.1 s) reaches its need, and
it gives back the impulse past its need. Numbers and their sources are in the
worklog section 12.

### 9.3 Pay

The Range carries all pay (the owner, 2026-12-07): the play room pays nothing.
The Range's wallet (`server/range_wallet.py`) pays each run as it ends, with
`server/range_progress.py` `run_pay`: a first clear pays the stage's first
prize, a repeat clear its repeat prize, a failed try its rate times its share
(at least 0.4). The wallet sells the kit (`range_buy`) and the browser keeps its
save (`squishy_range_v1`, sent back with `range_restore`). `ServerCore` holds no
money. The Range keeps its own measured limits: the room's lifted limits
(`server/limits.py`) never change a Range launch (`docs/PROTOCOL.md` 10.7).
