# Work log: Boop acts (branch `boop-acts`)

The job: the player plays the body in the air and at the hit, and how he
hits matters. The first milestone is the next build that the owner plays, on
the present body. It must be a thing that he feels in two minutes.

Each decision below has its reason. A number with the mark (dv) is a design
value. The design itself is in `docs/RANGE.md`, section 12. The code is
`server/range_acts.py`.

## What the player can do

- Three poses, three held keys: A is Curl, S is Brace, Space is Spread. With
  no key he is the body of before.
- The pop: let go of A or S when he is on a surface (or up to 0.15 s
  before), and he jumps back from it.
- One new training stage, the Wall Kick. It opens with stage 4, lends its
  kit and pays nothing.
- The same keys in the play room, while the Hand holds Boop and after the
  throw.

## Decisions

1. **Three poses, not five.** The orchestrator's second message folds
   "tense" and "strike" into one third pose and cuts grab, swing, punch and
   kick. I agree: one key for each pose, one pose at a time.
2. **The third pose is Brace: rigid, head first.** A leading part needs a
   reflex that turns him. I tried three leads. Feet first: the single-limb
   hurt rule breaks a leg in each hit (`pop leg_r`). Chest first: the same
   hurt as the tuck and a weak pop. Head first: stable in 0.3 s, and the
   hit is on one clear part. Head first stays.
3. **The turn of the brace is a reflex of his own body, not of the air.**
   The dart turns by the air and has a small couple at low speed. The brace
   uses a spring on the line from his legs to his head and a brake on the
   spin of his whole body (22 rad/s, 14 N m at most, both (dv)). The line and
   the spin go through a memory of 0.04 s. Without it the reflex drove the
   15 Hz ring of his body and never settled.
4. **A pose changes real body states only.** Curl: the goal places of the
   parts (a fold) and stiffness 0.7. Brace: a hold of each part in a braced
   shape (0.35 of the material's spring), stiffness 1.8, ring damping 3.0.
   The solver has one hook of four lines (`server/toy_backend.py`): the
   stiffness and the damping of the whole body. All the rest is in the
   Range world's flight pose.
5. **The pop has an energy rule and no timer.** The hold stores the work
   that a squash puts into it (85 %). A held pose gives nothing back. The
   pop gives the store back and adds the spring energy of the squash at its
   deepest point (250 J at most). The first form of the pop was stiffness
   alone: it gave 2.4 to 3.4 m/s and was not felt.
6. **The release arms the pop, and the stop of his body sets it off.** With
   the pop at the tick of the release, the window was 4 to 6 ticks and an
   early release opened his limbs into the wall (a limb gave out in 8 of 15
   flights). Now he holds his pose after the release until the push of the
   surface falls under half of its top value. The window is 11 ticks
   (0.18 s), and each release in it gives the same kick. This is the answer
   to "time to choose" with no slow motion.
7. **A folded limb passes its hit to the part behind it.** The hurt rules
   count the contact impulse of each part alone. A curled ball that landed
   on a folded arm tore that arm, so the protective pose was the dangerous
   one. In a curl the arm lies on the torso and the leg on the pelvis, and
   the load goes through them. The rule moves the limb's impulse to that
   part, by the curl's level. The whole hit stays the same. It acts only in
   a curl, so each old run is as before.
8. **In the room a held key keeps the pose through the stun of a hit.** The
   room makes him limp at a hard hit. With that rule first, no pop was
   possible in the room: the stun came at the same tick as the squash.
9. **The room keys act only while the Hand holds Boop** (and while an act
   key is down). A is the soften ray and S is the settings there. A second
   meaning of a key with no Boop in the Hand is a mode, and fewer modes is
   the rule.
10. **The Wall Kick is a training stage with a lent kit and no pay.** A
    paid stage needs its own measured economy window. A stage that pays
    nothing changes no economy rule and no gate. `goal_row` skips it, so
    the goals of the track are as before.
11. **Acts are off on the Far Field.** It has its own S key (TENSE). The
    two would be one key with two meanings there.

## What changed from the direction, and why

- **"The same launch with three poses gives three clearly different barrier
  damages": not true in this solver, and I did not fake it.** The push on
  the wall is 3273 N (Spread, slower in), 3658 N (Curl), 3733 N (no key)
  and 3900 N (Brace). A soft body at 19 m/s stops as a splat in 20 ms, and
  its whole momentum arrives in each pose. The pose decides who is hurt
  (the head's share: 0.39, 0.40, 0.55 and 1.19). The pop is the lever on
  the push (+11 %) and on the way back (2 times).
- **The review's "Spear" as a harder hit: wrong for the present body.** A
  rigid lead does not hit harder (3900 N against 3733 N), and it is a
  knock-out with the best helmet at 19 m/s. On the present hurt rules Brace
  is the risky pose with the strong pop (6.3 m/s back). It needs Body 2 or
  a stage made for it to pay off.
- **The review's two-minute proof (a slot, then a heavy barrier): not
  built.** A soft body squeezes through a 0.26 m gap at 15 m/s in each pose
  but Spread, so a slot asks for no pose.
- **One new stage, not two.** The second needs a pose that a stage can ask
  for beside the pop. See "What failed".

## What failed (measured, then taken out)

- A slab rule (pressure by contact area): the contact areas are all about
  300 cm2. No pose is sharper.
- A bounce of the braced body through the restitution: +5 to 9 % only.
- An automatic spring of the brace with no release: no gain.
- Rolling as an advantage of the curl: no pose rolls farther.
- The Wall Kick on a concrete wall: the plain bounce is 5 to 5.8 m/s
  already, so the pop is not needed. Foam is the surface that asks for it.
- A "Vault" door for the pop: +3 to 7 % push on that launch, with torn
  limbs.

## What is not proved

- The feel in a real hand. The page's rule released the key at a drawn
  distance from the foam. No person played it yet.
- The Wall Kick on Jelly, Rubber and Dough. All measures are on Gummy.
- The window on pulls under 0.6 and angles outside 26 to 32 degrees. A pull
  of 0.9 at 26 or 29 degrees knocks him out at the foam.
- The cost of the acts in real time on the page as a timing. The pictures
  run was not a timing run.
- The two Far Field faults of the play-through (the first flight with no
  key, and Band Crew level 3 against level 2) stay parked. Each needs new
  numbers for the field and a proof over many flights. That is not cheap.

## Air in flight: what a stage can build on (from Body 2)

From branch `body-2c` (`docs/worklog/opus-body-2.md`). Body 2 is Boop's
body on the Range now. The air key works in flight on each stage and on the
Far Field: hold D to puff him up, release D to blow the air out. At the
launcher D pans the view, as before. The code is `server/body2_air.py`.

The limits. A full lung holds a full puff for 2.5 s. It fills again in 3 s,
but not while he puffs or lies flat. An empty lung blows the air out. A new
puff needs a new press. Each new body at the launcher has a full lung and
his own size.

The air states and what they do in flight (Gummy, measured):

| state | what it does | measure |
|---|---|---|
| Balloon (D held) | Light: a lift of 0.7 g at the full puff. The Range's own air acts on his bigger skin. | A drop from 12 m at 15 m/s: 2.37 s in the air (own size 1.57 s), 92 m (82 m). |
| Balloon at a hit | Bounces: the bounce rises to 1.0 at the full puff, on the room planes, the pieces and the Far Field's bands. | Turf at 18 m/s and 6 m/s down: rebound 6.0 m high (own size 0.7 m). |
| Pancake (D released after a puff) | Flat for 0.7 s. From 0.2 to 0.55 s after the release he is 0.06 to 0.18 m high (his own height is 0.39 m). Slides: grip 0.1 of the material's. A hit stops in him. | Turf: 16.2 m/s after the touchdown (own size 11.4 m/s). |
| Pancake under a gap | Slides under a plank that stops him at his own size. | Room, 3 m/s: a plank 0.22 to 0.30 m over the floor stops his own size; the pancake passes under each. |
| Pancake on the pond | Skims as a spread body does. | 22 m/s, 5 m/s down: one skip, 0.53 m high (own size sinks). |

A blow-out is no hit: the Range reads no crush from it, and the page shows
no stars.

What a stage can use:

- A low slot under a beam (lower than 0.30 m): only a pancake passes. The
  flattest part is 0.2 to 0.55 s after the release, so the blow-out must
  come just before the slot.
- A high ledge or a far landing: a balloon's bounce or float reaches it. The
  lung (2.5 s) is the cost: an empty lung drops him.
- A pond lane on a stage: a pancake skims, his own size sinks.
- A brace with a puff is the firmest body (firmness = air^2 x the act's
  stiffness). But on Body 2 the brace gives no bounce now, because of the
  acts' damping of 3.0. The orchestrator passes that point to this session.

### The poses on Body 2: one test fails (for this session)

`test_same_launch_at_one_wall_the_pose_decides_who_is_hurt` fails with Body
2 on the Range. The wall launch of `tests/server/range_acts_proof.py`:

| pose | Body 1 | Body 2 |
|---|---|---|
| tuck: size, head share | 0.42 m, 0.39 | 0.50 m, 0.47 |
| curl: size | 0.27 m | 0.43 m (the test asks under 0.75 x the tuck) |
| brace: head share, result | 1.19, a knock-out | 0.84, weak (the test asks over 2 x the tuck, and a knock-out) |
| brace with the pop | | 1.19, a knock-out |

The causes. Body 1's curl lost 10 percent of his volume to make its ball.
Body 2 keeps his volume, and the breath holds the ball open (0.37 m with the
breath off). The skin's soft pull lets the head spread the brace's hit. A
lead: CURL_GAIN times 1.5 gives a ball of 0.35 m (0.70 of the tuck) at the
same wall force. Times 2 gives 0.46 m. The other tests of the acts pass on
Body 2 (the Wall Kick too). The numbers of the poses are this session's:
`body-2c` does not change them.
