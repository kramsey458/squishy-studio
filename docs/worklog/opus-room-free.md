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
