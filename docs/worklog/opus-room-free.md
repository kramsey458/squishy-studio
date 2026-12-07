# Work log: the room with no money (branch `room-free`)

The owner's decision (2026-12-07): "play room is 0 money, just vibes and
experimenting and exploiting limits of the system, Range carries all pay and
progress". Plan of record: `docs/MVP.md` (draft 6).

## Decisions

1. **The room's money paths are gone, not switched off.** `ServerCore` holds
   no economy: no `reward` events, no `unlock` events, no `SCENE.economy`, no
   `buy` or `restore_economy`. The client has no money pill, pops, motes,
   strip, ranks, goals, stars, shop row or shop panel: `client/src/economy.js`
   and `client/src/economy_hud.js` are deleted, with their Node test and Mac job.
2. **Every tool is open from the first tick.** `unlocked_tools` is every tool
   of the backend. A command tool is refused only when the backend has no such
   tool (heal on the CPU stand-in). The "Unlock All" button, the "Free Play"
   setting and the sandbox badge are gone.
3. **`set_sandbox` and `restore_unlocks` stay as accepted commands with no
   effect.** The WebGPU page's in-browser hub (`client/src/webgpu/webgpu_hub.js`,
   owned by big dawg) still starts with a short tool list. The client sends
   every `HELLO.tools` id once with `restore_unlocks`, so that page opens every
   tool too. `client/webgpu.html` still has the old Sandbox controls: `hud.js`
   hides them, because this branch does not edit that file.
4. **`server/economy.py` stays as a library.** The `range` branch builds its
   wallet and run pay on it (`Economy.on_run`, `server/ramp.py`). To delete it
   here would break the Range's join. Its pure tests stay. The 8 tests that
   drove room pay through `ServerCore`, and `tests/server/measure_economy.py`,
   are gone. The force report types stay in it: the stand-in imports them.
5. **Old saves load with no error.** The client no longer reads the old keys
   `squishy_economy_v1` and `squishy_unlocked_tools`. It leaves them in the
   browser storage as they are, so the Range can choose to carry the old money.
6. **The reusable money parts for the Range are one module:**
   `client/src/range_money.js` (tests: `tests/e2e/test_range_money.mjs`).
   It has no room code and is not wired. Calls: `createWallet`,
   `walletFromJSON`, `mountMoneyPill(host).set(cents)` and `.pulse(big)`,
   `mountMotes({target, onLand, avoid}).send(fromXY, cents, big)`,
   `mountSideLog(host, {place}).add(entry)`, and the pure `moteCount`,
   `usualPay`, `rollValue`, `addToLog`, `logLineText`, `formatMoney`,
   `formatForce`.
7. **The limb switch (branch `limbs`) is left out.** A merge of `limbs` into
   main conflicts in `server/toy_backend.py`, and `limbs` carries the room's
   ramp and pay code (`server/economy.py`, `client/src/economy_hud.js`,
   `server/ramp.py`). It does not join with no conflict.
8. **The Mac controls job measures a tap by Boop's core speed** (a jump of
   0.05 m/s or more), not by the pay of the tap.

## No felt caps (the owner's second addition)

The owner (2026-12-07): "no caps on ball/throwing etc it feels lame i want the
absurdity to be felt and experienced", and "for the rest of the tools in
general defy the limits the absurdity is the fun". Each limit has one home:
`server/limits.py`.

### The clamps

| Clamp | Old value | New value |
|---|---|---|
| Vertex speed of Boop (absolute) | 21 m/s | 400 m/s (the safety limit) |
| Shape speed of Boop (relative to his centre of mass) | none (the 21 m/s above did this job) | 21 m/s, kept: see "Limits that stay" |
| Rollback guard on vertex speed | 37.5 m/s | 600 m/s |
| Prop launch (`throw_prop`, slingshot) | 15 m/s, a full charge 26 to 32 m/s | 400 m/s |
| Charged throw (hold) | `at_full` (26 to 32 m/s) at 1.05 s | overcharge: e for each 0.8 s more, up to 400 m/s (about 3.1 s) |
| Hand fling of a prop or of Boop | 15 m/s | the hand speed, boosted past 12 m/s (gain 4), up to 400 m/s |
| Slap | 14.5 m/s | boosted past 14.5 m/s (gain 6), up to 400 m/s |
| Grab cursor speed | 14 m/s | 400 m/s |
| Nail drag | 7.5 m/s | 400 m/s |
| Held prop | 13.5 m/s | 400 m/s |
| Bat tip speed | 21.75 m/s | 400 m/s |
| Bat swing | 18 rad/s | 160 rad/s |
| Fan boost | 2.0 | 0.25 x the pointer speed (pointer up to 400 m/s) |
| Spin of the whole body that the damping keeps | 14 rad/s | 100 rad/s |
| Nail cord slip | 0.14 m | 6 m (safety) |
| Nail hold under a Hand yank | 1x | 1.0x in a 1.3 m room to 2.0x in the 2.4 m room, more in a wider built room |
| Static nail hold | 0.75 m | unchanged |
| Slingshot pull (client) | full at 148 px, e per 85 px past it (set on the owner's phone) | full at 200 px, e per 128 px past it; 400 m/s at about 520 px of mouse drag; scaled down on a screen under 720 px |

### Limits that stay, as measured

- **The safety limit, 400 m/s.** `tests/server/measure_absurd.py` throws each
  prop at 30 to 400 m/s into Boop and into the wall, and flings Boop into a
  wall, in each of the 4 materials. The first breaks come at 1000 m/s (a crate
  tunnels through Boop, Gummy is out of shape for 5.8 s). At 2000 m/s Boop
  leaves the room. So 400 m/s keeps a margin of 2.5.
  With the heal (decision 10), the grid of 140 runs at 30 to 400 m/s passes
  140 of 140: no NaN, no tunnel, no rollback, the worst skin edge 29 times
  rest for one frame, no tet inverted for more than 2.0 s, the worst tick in
  the first second after a hit 11 ms.
- **The shape speed, 21 m/s relative.** With no relative cap, a 400 m/s
  bowling ball threw single vertices across the room: skin edges 207 times
  their rest length for one frame. The clamp is relative: the body as a whole
  flies at up to 400 m/s. With it, the worst edge is 29 times rest for one
  frame, and the skin is back in shape within the material's time.

### Decisions

9. **"Inverted" is below -5 % of rest volume.** A sole tet pressed flat on the
   floor is not inverted. A run passes when no tet stays inverted for more than
   3 s and the volume comes back within 3 s plus 2.5 times the material's
   recovery time.
10. **A last-resort heal.** One case of 140 (Jelly, the bowling ball into the
    wall at 120 m/s) left a tet inverted for 4.2 s, and an earlier crate case
    left 19 for 8 s. Shape matching cannot turn a tet that it fits right side
    out. So, after 2 s inverted, the heal moves the tet and the tets that share
    a corner with it a quarter of the way to a rigid fit of their rest shape,
    10 times a second. It never touches a healthy body. A region within one
    tet of a nailed vertex waits until the nail goes: a nail can hold tets
    inside out (55 in the four-limb hang of gate H1), and to move the free
    vertices around them only fought the nail (that Boop never came to rest,
    0.073 m/s after 10 s). The stuck time goes on, so the region heals as soon
    as the nail goes. The 120 m/s case now clears at 2.0 s. Cost: 0.5 ms for a
    check with nothing stuck, 2.2 ms for 9 stuck tets.
11. **The nail hold grows with the room's width.** With a hold of 4 the nail
    never ripped in any room: that loses the rip-out. In the phone room
    (1.3 m) the walls stop Boop at a 0.36 m cord, so the old hold stays there.
    In the 2.4 m room a hold of 2 rips at a cord of 0.48 to 0.57 m under a
    yank of 6 to 30 m/s. A slow pull holds. Two tests now yank at 6 m/s.
12. **No number over the play space.** `AIM_SPEED_NUMBERS` in
    `client/src/controls_logic.js` is off. The aim shows the danger past
    32 m/s: violet, thicker, and it trembles. The pills keep their guidance
    words only.
13. **The slingshot pull is set for a desktop mouse** (the owner: desktop is
    the target). The touch path stays: the same curve scales with the short
    side of the screen.
14. **The shape clamp adds no momentum along the body's motion.** A first
    version gave all the momentum that it took from fast vertices back to the
    whole body. The old vertex cap lost that momentum, so a sane 32 m/s bowling
    ball now threw Rubber Boop harder than before: his head came up at 2.18 s
    (the gate is 1.5 s, `tests/server/test_recovery.py`). With no give-back at
    all, a crate at 120 m/s crushed Jelly Boop into the wall and stayed inside
    him for 3 ticks. The rule now: when the clamp would push the body on along
    its motion (Boop flung into a wall), it gives all the momentum back. In a
    hit it keeps a loss of at most 0.3 m/s of the mean velocity per substep
    (`BODY_SHAPE_LOSS_MS`) and gives the rest back. Measured, the loss in one
    substep is 0.05 to 0.21 m/s in a sane hit (30 to 32 m/s, 4 materials),
    0.5 at 60 m/s and 1.4 to 6.8 at 120 to 400 m/s. So a sane hit is as
    before, and an absurd hit throws Boop clear.
15. **The sound budget holds at 400 m/s.** Session E of
    `tests/e2e/sound_sessions.py` (20 s: each prop at 400 m/s into Boop and
    the wall, Boop flung at 400 m/s into a wall, an overcharged bowling ball,
    five bowling balls in one second) rendered through the real AudioManager:
    worst second 6 starts (the limit is 6), mean 2.4 a second, at most 4
    voices at once (the limit is 6), no clipped sample, true peak -4.5 dBTP.

### Checks (desktop is the target)

- `pytest tests/server` (the soak deselected): 146 passed, 1 skipped.
- `node --test tests/e2e/*.mjs`: 157 of 158. The one fail is the known one:
  the Python reference codec test starts a `python` that is not on the path
  of this PC.
- `tests/server/measure_absurd.py --boop`: 140 of 140.
- `tests/e2e/preview_smoke.py --no-touch` (new switch: no phone page) at
  1280x720: 0 console errors, no failed request, no speed number on a 500 px
  bowling ball pull, no money text on the page. The screenshot shows the
  violet absurd aim and no number over the play space. Its check of the
  worker's tick rate (over 30 a second) fails on this PC with software
  rendering for main too: main 29.8 and 19.4, room-free 28.5 and 29.6, run
  back to back.
