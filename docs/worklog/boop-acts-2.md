# Work log: Boop acts, second milestone (branch `boop-acts-2`)

The job, from the orchestrator: the pop becomes the core move of the Range.
Five items: stages that teach the pop and pay, Brace as the risk pose, the
pop on the Far Field and in the room, the pop on each material, and the two
worst faults of the Far Field.

Each decision below has its reason. A number with the mark (dv) is a design
value. The design is in `docs/RANGE.md`, sections 11 and 12. The wire is in
`docs/PROTOCOL.md`, sections 10.9 and 10.10.

## What the player gets

- Five pop stages in a chain after stage 4: Wall Kick, Back Door, High Pad,
  Steel Wall, Kick Hop. Only a pop clears each one. Each one pays.
- The ready moment on Boop's body: a warm glow, a pale flash and one short
  sound. No text over the play space.
- The pop on the Far Field: let go of S just before the ground.
- A lawn in the launch yard: the first flight of a new player ends whole.
- A Band Crew that does not make a near flight shorter.

## Decisions

1. **The arm time is 0.25 s (dv), not 0.15 s.** The first build gave the
   player 9 ticks before the stop. A person cannot hit that at each try.
   With 15 ticks, a release 0.20 s, 0.10 s and 0.03 s before the contact
   clears with the same force, and a release 0.45 s before it fails
   (`tests/server/test_range_pops.py`).
2. **The stages open in a chain (`opens_with`).** Each stage teaches one
   step: a kick, a kick round a corner, an aimed kick, the brace, a chain of
   two pops. A list of five open stages at one time teaches nothing.
3. **The pop stages are course rows, not rows of the track.** The track's
   six stages and their gates stay as written. The chain comes after
   stage 4, where the player has the kit for it.
4. **The Wall Kick pays now ($60 first clear, dv).** In the first milestone
   it paid nothing. As the first stage of a paying chain with no pay, the
   model's new player had 8 to 10 runs with no buy there. That breaks the
   shop's rule (5 at most). With $60 each of the 12 model journeys keeps
   each rule.
5. **The pay of the other four: first clears $250, $270, $290, $310 (dv),
   rate 0.4 of the first clear.** They sit between stage 4 ($210) and
   stage 5 ($330). A failed try touches no goal, so it pays the least share
   (0.4) of the rate: $40 to $50, as a weak try on stage 4 or 5 pays.
6. **The economy model has a player who clears the chain** (`play(...,
   pops=True)`, `POP_TRIES`). The tries for each clear come from the measured
   clear counts. Result: runs for each buy 1.87 to 2.75, the longest gap 4
   to 5, the dream gaps 7 to 8. The player who skips the chain is the model
   of before, and its test is not changed.
7. **A steel plate is a new piece kind (`plate`).** Foam is dead and soft.
   Steel is dead and hard: a soft body stops on it, a braced body comes
   back. It is a wall and no goal, so the goal rules do not change.
8. **The Steel Wall is the brace's stage, with the true trade.** The order
   said: the brace pop clears what the curl pop cannot. The measure says no:
   at one wall the two pops give the same speed back (4.6 against 4.7 m/s).
   I did not fake a multiplier. The real difference is timing. A held brace
   comes back off steel with no timing (12 of 20 clears), and his head takes
   it: with the helmet under the Dome Helmet it is 1 clear of 20 and 13
   knock-outs. The timed curl pop clears 15 of 20 with either helmet. So the
   choice is "timing" or "helmet", and the helmet makes the brace safe.
9. **The Kick Hop's goal is a glass pane, not a drum.** A drum under the
   roof took the hop in 4 of 16 launches. A pane at 7.6 m takes it in 7 of
   20. It is the last stage and opens nothing, so a hard stage blocks no
   one.
10. **The ready moment is light on his skin, not a shape.** His shape is the
    solver's shape, and the pose changes it already. A glow needs no new
    geometry and reads when he turns. The glow has three steps (ready,
    squash, armed), the pop is one flash and one sound, and a release with
    no pop is silent.
11. **The Far Field's pop is the move of the stages on the key that the
    field has (S).** No new key. The release of TENSE arms it for 0.25 s.
12. **The pop adds a constant 3 m/s (dv), scaled by forward speed.** His body
    has a constant store, so a pop at 100 m/s adds no more than a pop at
    10 m/s. With the full 3 m/s at each speed a player hopped on one spot
    with no end (18 pops in a row moved him 2 m each). Now the pop is full
    from 8 m/s forward and a share under that.
13. **A pop cuts the touchdown's drag to 35 % (dv).** This is the skill of
    distance: a chain of pops keeps the speed that plain bounces lose.
14. **The lawn (first fault).** The yard is soft from 6 m on: it takes
    55 % of a touchdown with no hurt and gives 80 % of that back (dv). A
    lawn that only takes speed cut the weak kits' flights from 60 m to 33 m,
    so the give-back is a necessary part of the lawn.
15. **The Band Crew (second fault): the harder fling is for lap 3 and each later lap (dv).**
    See "The Band Crew" below.
16. **Solver changes stay small.** `server/toy_backend.py` has three new
    lines: it sends the acts' extension. The Far Field's pop and the lawn
    are in `server/range_far.py`.
17. **The windows of the stages are a data file, not numbers in a test**
    (the orchestrator's order of 2026-12-09: Body 2 comes to the Range, and
    each window gets a new measure). See "For the session that puts Body 2
    on the Range" below.

## For the session that puts Body 2 on the Range

I did not fit the pop stages by hand to launch numbers. The design values
are the geometry of each stage and the need of its goal
(`server/range_flight.py`). One file has each measure:

    python tests/server/range_pops_proof.py --windows

It flies 567 launches (about 3 minutes with 6 jobs) and writes
`tests/server/range_pops_windows.json`: the result of each launch of each
grid with each player (no key, key held, pop, one pop, brace), the counts of
clears and of hurt runs, and the `picks`. The picks are the launches that
`tests/server/test_range_pops.py` flies. A rule finds each pick: I typed no
number. The command ends with exit code 1 and names the property when a
stage has no launch for it.

After a change of his body:

1. Run the command and commit the file.
2. Run `tests/server/test_range_pops.py`. A missing pick is a failed test:
   that stage lost that property and needs a new look at its geometry.
3. The tables in `docs/RANGE.md` (section 12) and in this file are the
   measure of 2026-12-09 on Body 1. Write them again from the file's
   `clears` and `hurt`.
4. `POP_TRIES` in `tests/server/range_economy.py` (the tries that the
   model's player needs for each clear) come from the clear counts. Look at
   them again when a count moves by more than a few launches.
5. The Far Field's measures: `tests/server/measure_far.py` (the policies
   `popper`, `skipper` and `nokey`) and `tests/server/far_crew_proof.py`
   (the Band Crew's table).
6. The page's proof with real keys: `tests/e2e/range_acts_shots.py` (plays
   D, P, S, J for the stages and F for the Far Field).

## Measures

### The stages (Gummy)

`tests/server/range_pops_proof.py`. Clears of 9 launches (Wall Kick) and of
20 (each other stage), with the release 0.10 s, 0.20 s and 0.03 s before the
contact.

| Stage | No key | Key held | Pop |
|---|---|---|---|
| Wall Kick (700 N) | 0 | 0 (4 N at most) | 7, 7, 8 |
| Back Door (550 N) | 0 (82 N) | 0 (85 N) | 10, 11, 12 (1 knock-out) |
| High Pad (600 N) | 0 (6 N) | 0 | 13, 10, 14 (3 knock-outs at pulls of 0.75 and more) |
| Steel Wall (700 N), Dome Helmet | 0 (94 N) | Curl 0 (23 N), Brace 12 | Curl 15, Brace 12 (1 knock-out) |
| Steel Wall, the helmet below | | Brace 1 (13 knock-outs, head) | Curl 15 (1 hurt) |
| Kick Hop (350 N) | 0 (76 N) | 0 (7 N) | Two pops 7, 7, 7 (2 knock-outs). One pop 3. |

### The materials

Clears with a pop, and with no key.

| Material | Wall Kick | Back Door | High Pad | Steel Wall | Kick Hop | No key | Brace on steel |
|---|---|---|---|---|---|---|---|
| Jelly | 7 | 5 | 14 | 7 | 3 | 0 on each | 9 |
| Rubber | 3 (3 hurt) | 6 (5 hurt) | 8 (6 hurt) | 9 | 3 | 4, 3, 11, 5, 0 | 0 (17 knock-outs) |
| Dough | 3 | 9 | 4 | 5 | 0 | 0 on each | 6 |

No rule sets the difference: it comes from each material's own spring and
damping. Rubber bounces alone, and the pop on top hurts him. Dough is dead,
and the pop is all the spring that he has.

### The Far Field's pop

`tests/server/measure_far.py`, policies `popper` and `skipper`, 4 kits with
5 pulls each: the popper is farther or equal in 16 of 20 flights. The middle
flight is 394 m against 176 m. Examples: 1048 m against 244 m, and 121 m
against 31 m.

### The first flight

Free kit, no key, 18 launches. Before: 10 of 18 knocked out (head), at 15 m
to 49 m. With the lawn: 18 of 18 whole. The lawn against no lawn on 12 weak
kits with two ways to fly: 23 of 24 flights within 4 m, one longer (88 m to
123 m). The model's Far Field table has one changed row, (1, 0, 0).

### The Band Crew

The fault: a higher level made some flights much shorter. Of 12 launches
at 4 levels with the old rule (each band flings 10 % harder for each level):
the means were 7.2, 7.6, 9.8 and 10.8 km, 6 of 36 pairs were shorter, and two
flights fell to less than half (8.0 km to 3.9 km, 11.1 km to 4.0 km). A near
band threw him over the next ones.

Three rules, the same 12 launches:

| Rule | Means (km) at levels 0 to 3 | Shorter pairs of 36 | The worst |
|---|---|---|---|
| Before: a harder fling at each band | 7.2, 7.6, 9.8, 10.8 | 6 | 0.36 of the level below |
| A harder fling in the crew's own new laps only | 7.2, 7.4, 7.4, 7.6 | 1 | no reward |
| More wind time only (20 s for each level) | 7.2, 7.5, 7.6, 7.6 | 0 | no reward |
| A harder fling from lap 3 on (chosen) | 7.2, 8.2, 10.5, 11.5 | 5 | 0.68 of the level below |

The chosen rule, 30 launches at each level
(`python tests/server/far_crew_proof.py`, three kits, two ways to fly, five
pulls): means 7.5, 8.1, 10.5 and 12.1 km, middle flights 7.9, 8.1, 10.5 and
12.9 km. 12 of 90 pairs are shorter at the higher level, by 32 % at most.
7 of 30 launches have a level that flies shorter than level 0 (by 19 % at
most). No flight falls to half. Three of 60 flights at levels 2 and 3 end in
a knock-out (head).

The repair is not complete, and I say so: the reward is there in the mean
and in the middle flight, and the collapse is gone. "Never shorter for each
launch" is not there. The wind time of the crew (3 s for each hit and level)
changes his path from the first band on, and a chain of catches is not stable
against a small change. The rule with no shorter pair gave no reward.

## Not proved, and known gaps

- No person played these stages. Each clear count is from scripted keys.
- I tuned the stages for Gummy. I measured the other materials and did not
  balance them: Rubber clears most stages with no key.
- The Kick Hop clears in 7 of 20 launches, and one kick alone clears in 3 of
  20. It is the weakest stage.
- A hard launch on a pop stage can knock him out at the foam (1 to 3 of 20).
- The Band Crew still has pairs of levels in which the higher level flies
  shorter (see the table). A harder fling in a chain of catches can not be
  "never shorter" for each launch.
- Several rows of the model's Far Field table differ from a measure of
  today with the lawn off too: they were stale before this work. I changed
  only the row that the lawn changes.
- The model does not count the popper's longer flights as more pay. On a
  weak kit a popper flies up to two times as far.
- A replay frame has no acts, so a replay shows no glow.
- `no_pay` and `note_clear` have no course now and no test.
