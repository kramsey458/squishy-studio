# contraption-1: a machine whose pieces act on each other

Branch `contraption-1`, from main at a0c053a. 2026-12-10.

## 1. What the player does

- Each piece has a red plug. He drags it onto another piece: a red wire hangs between the two.
- When the first piece goes off, a spark runs along the wire and fires the second one.
- A piece with a wire into it waits for its spark. A catch piece (kicker, spring, cannon, wobbler) holds him until its spark comes (8 s at most).
- The same drag a second time cuts the wire. A piece has 3 wires out at most, each 60 m at most.
- The tray says it when he has two plugs and no wire: "Drag a red plug onto another piece: a wire. A wired piece waits for its spark".

A piece goes off when it acts on Boop, when he gets on it (a belt), when he or a falling block presses it (a button), when a block of a breakable breaks or falls, when a fan first lifts him, or when a spark fires it.

## 2. The new pieces

- Button (ground, one in the box): he rolls over it, or a falling block presses it. It only sends sparks.
- Weight (air): an iron block on a crane hook. A spark (or a bump from him) drops it. It is a real block of the block world: it falls, hits and rolls.
- Seesaw (ground): a plank with a cup at its low front end and an iron pad at its high back end. He lands or rolls into the cup and sits there (8 s at most). A heavy block on the pad, or a spark, swings it: it throws him along its arrow at 22, 30 or 40 m/s. The cup sends its own sparks when he sits down. Wire it to a weight over the pad.
- Conveyor (ground): a belt that carries him at 7, 10 or 14 m/s. With a wire into it, it stands still until its spark.
- Zip line (air): a wire down (or up) from a post. He grabs the trolley as he passes, rides to the end (20 to 38 m/s), and the wire's spring flicks him up a little.

A spark into an old piece: a wired fan is off until its spark. A wired kicker, spring, cannon or wobbler holds him until its spark. A spark into a breakable sets it off: barrels blast, glass shatters, a tower tips over, crates jump.

## 3. How it looks and sounds

- The wire in the hand is green over a piece that may take it and red over one that may not. Gold rings mark the plugs that it may go to.
- In a run a spark (a white-gold dot with a halo) runs along the wire, and the wire turns gold behind it.
- A part that goes off shows a gold ring that grows and fades, and makes one short sound. A spark that leaves makes a short tick.
- A wired piece that waits pulses gold on its plug, faster while it holds him.
- The button sinks and glows. The belt's slats run. The plank swings. The weight falls as its real block. The trolley runs down the wire.
- Nothing is text over the play space. The camera does not move for any of this.
- The sparks, rings, plugs and cables grow with the view's width, so a wide view still shows the chain.

## 4. The best chain (built and played on the page)

Headless Chrome, the built preview, sling pull 0.6 at 40 degrees, the pieces at their second strength:

1. Conveyor at 16.5 m.
2. Seesaw at 22.8 m, aimed at 55 degrees.
3. Weight at 20.6 m, 5.5 m high (over the seesaw's pad). Wire: seesaw to weight.
4. Cannon at 49 m, 26 m high, aimed at 35 degrees.
5. Weight at 53 m, 8 m high. Wire: cannon to this weight.
6. Button at 53 m, under that weight. Wire: button to cannon.

He lands on the belt, and the belt carries him into the cup. The cup's spark drops the weight on the pad. The plank slams up and throws him. The cannon catches him 26 m up and holds him. Its spark drops the second weight on the button. The button's spark runs back up to the cannon, and the cannon fires. 163 m (27 m with no machine), the same in two runs.

Other runs: the seesaw and its weight only, 123 m. A zip line at 7 m, 8.5 m high, aimed at -8 degrees: 96 m. A button at 15.7 m wired to a fan at 20 m: the fan starts on the spark and lifts him to 24 m (41 m).

The page kept 60 ticks a second in each run.

## 5. Fixes on the way

- A wide view draws a grown Boop (the far view's hero size). He grew about a point near his bottom: right on the ground, wrong on a part. In the seesaw's cup he showed 4 to 5 m over the cup, and on a zip line over the wire. Now on a part he grows about his real bottom, and in an air piece about his centre (`range_mode.js` stepFar, `machine_view.js` supportUnder).
- In a wide view the turn handle took a press on the plug. Now the nearer one takes it.
- The track's wreck card does not show for a track with only contraption parts.

## 6. The code

- `server/machine.py`: the pieces, the wires (`Placed.to`, `Machine.link`), `MachineRun._contraption` (sparks, presses, drops, the parts' places), `_fire`, `_send`, the seesaw and zip line acts, the hold of a wired catch. The snapshot extension 0x0110 has a tail: the sparks (from, to, progress) and the live parts (id, state, a, b, c).
- The parts are fixed slabs in the block world (`server/wreck.py`: a slab may have an angle). A weight's slab becomes a free block when it drops. The seesaw's plank turns with the swing.
- The belt is a deck box with a speed (`range_world.py` `_deck_contacts`). The command `machine_link` makes or cuts a wire.
- Client: `machine_logic.js` (the wire rules), `machine.js` (the drag), `machine_view.js` (the parts, wires, sparks and sounds), `protocol.js` (the tail).

## 7. Not done

- A grown Boop in a wide view still floats over the ground after a bounce. This was there before this branch.
- The player puts a weight over a pad by eye (no snap).
- No work on prices, strength or pay. The old machine tests pass. There are no new tests.
