# Roadmap: how the build runs for days with little input

The orchestrator owns this file. `docs/STATE.md` says what is true now. This
file says where the build goes and how it keeps going without the owner. The
build specification stays binding: its gates are never lowered.

**This file is the soul of the project** (the owner's words, 2026-12-06). Every
agent reads it before its first task. A plan that disagrees with it is wrong,
or this file must change first.

**Until the MVP is live, `docs/MVP.md` is the plan of record** (2026-12-07). This
file is the long view. Where the two disagree, `docs/MVP.md` wins.

## The owner's words

- "the physics must feel impactful and really wow the user with Boop"
- "pushing the frontier of ragdoll soft body physics sim"
- "this is not just code, but an emulation of the philosophical art of
  mastering a physics simulation as derived from the inputs of the natural
  world"
- "boop can become the proving grounds for the most fantastical and amusing
  ideas rooted in physics"
- "concepts, ideas and physics game engine implementations that have never
  before been seen in anything"
- "If no is the answer, that is unacceptable. Reframe and solve."

## The vision in one paragraph

Boop is a piece of living soft matter that a player can touch, from anywhere.
The matter is true: a hit travels through the body as a wave, and the body
rings at its own frequencies for as long as its material says. The matter
never breaks: no self-intersection at any speed the player can produce. The
matter is fast: 60 pictures a second on one GPU, also on the frame of a hard
hit. The matter is alive: it acts from the inside with muscles that are part
of its own flesh, it senses, it remembers, and the player feels and hears its
body. The engine under it is a registry of physical laws on one potential, so
a new idea is one more term with one test.

## The game: force pays

The owner described the architecture of the game on 2026-12-06, after the first
play: "a way to gamify it by awarding money for the amount of physical
force/newtons applied to Boop, which incentivises users to think creatively
and outside of the box for ways to inflict maximum physics pain, creating a
gamified system that rewards and encourages exploration of the soft body
physics sim". A fist is "an example of one tool we can use, not a core
requirement".

So the game is one loop on top of the matter:

1. **The reward comes from the physics, never from the tool.** The solver
   measures what Boop's body received: impulse in newton seconds, peak force
   in newtons, strain energy in joules, stretch, speed. Money is a function of
   these measured numbers only. The numbers on the screen are the solver's
   numbers, in real units.
2. **A tool is one entry in a registry, like a law.** A new tool, toy or
   physical law needs no reward code. It earns because it moves real force
   into the body. This is why a new idea is cheap to add and at once part of
   the game.
3. **Creativity pays more than repetition.** The same act again pays less. A
   new way, a combination, a record or a discovery pays more. The player is
   paid to explore the simulation.
4. **Money buys more ways to apply force:** tools, toys, materials, rooms.
   Each purchase opens new experiments, and the loop starts again.
5. **Boop is a character, not a target.** Its mind, voice and face answer the
   play. This is what makes the player come back to this buddy.

The game that inspired Boop is studied for why players returned to it. Boop
builds on the idea and is never a copy of it.

What the first pass of that study says (five videos, the game's pages, player
threads; a larger study is running):

- The loop of money for each hit and a shop with the next price in sight is
  the core, in the maker's own words.
- The buddy's mood is the strongest reason to return in what players write:
  it is sad, it fears the pointer, it hides, it is happy when treated well.
  Care sits beside violence, and players return for both. Boop's mind must
  show in the first minute.
- The safest way to earn was called boring, and players enjoyed finding
  exploits. So: less pay for repetition, and a clever trick is a discovery
  that pays well once.
- Bought rule changes (low gravity and others) renewed the sandbox. In Boop
  a player buys a law of physics: each law of the research track is content.
- The sandbox ended when everything was bought. Depth must come from records,
  discoveries and new laws.
- Lost saves, ads, timers, paywalls and a forced connection made players
  leave. Boop has none of these, and a save is never lost.
- New players did not know what to do, and aiming was hard. Each tool
  explains itself in one line.

What the second pass adds (12 more videos and their top comments):

- The loop and the mood are confirmed by count. The reaction of a cute
  character to what the player does is what people quote from every game of
  this kind.
- The strongest numbers of the study are against the later mobile game: ads,
  a forced connection and items taken away. This is the largest lesson.
- A sandbox with no goal was called a lack, and the first game was thin for a
  long session. Boop gets optional challenges that the measured physics can
  judge. No goal is forced.
- Misuse of a tool is play. Tools must combine and must work in ways that
  nobody planned. The pay for a new way is the right rule.
- The games that lasted ten years had a steady flow of new things and powers
  that change what things do. The registry of tools and laws is that flow.
- People ask for this game again, and they played it in a browser with no
  install. A page that opens at once, on a phone too, is the right channel.

What the study of the genre adds (ten later games; a small sample of reviews,
so each line is a sign and not a count):

- Each toy that held players for years has things made by players. In Boop a
  shared thing is data only: a setup, a replay of a record hit, a challenge,
  a drawn face. Boop never runs code from a player. The largest sandbox of
  the genre lost players to harmful mods.
- No game of this kind gives optional goals in a free toy: the buddy games
  have money with no missions, the sandboxes have no loop. Boop has both.
- No game lets the player keep and grow one character over time. A Boop that
  remembers the player is new.
- A purchase that is the same thing with a new look is disliked. Each
  purchase changes the physics or the play.
- A challenge never locks the sandbox, and nothing interrupts play.
- The first game had a top prize that gave the player power over the game
  itself. Boop's top prize is the laws laboratory: the player sets the laws
  of physics by hand.
- Players shared ways to earn for years, and most were combinations of two
  things. A combination pays. The one exploit to prevent is pay with no play.
- An update reset each player's save in the first game. Each update of Boop
  moves the old save forward, and a test proves it.
- A warning from about 840 reviews of seven physics toys: the toy nearest to
  "points for damage" bores its players in hours ("fun to mess around in,
  but gets boring fast"). Points alone do not hold a player. The economy
  needs the character, the goals and the variety around it.
- New content that breaks in the same way does not help. Each new tool or
  law must change Boop's body in a way that the player sees at once. This is
  a test for each entry of the registry.
- Players with hundreds of hours build things and share them. Destruction
  starts the play. Creation keeps it. Later: setups that a player builds
  around Boop and shares as data.

## Four layers, in the order they depend on each other

| Layer | Means | Main items |
|---|---|---|
| 1. True matter | energy moves as in nature | second-order time stepping with a designed ring time for each material; impact data for sound and picture; materials as laws (flesh, dents, bruises) |
| 2. Never break | the contact guarantee stays exact | DAT contact, measured by the gates `I_self`, depth, inverted tets |
| 3. Fast | the frame gate | contact refresh (one-pass detector, a reference that moves with the body), step-scale wake-up, adaptive iterations, a fine-tuned optimizer |
| 4. Alive | Boop acts, senses, remembers | internal muscles with an energy governor, reflexes, a learned motor system; touch, body sound, voice, mind; the face |

## Lanes that run at the same time

Each lane has one owner at a time and its own files (`docs/AGENTS.md`).

| Lane | What runs in it | Limit |
|---|---|---|
| A. Milestones (M0 to M4) | the specification's build, gate by gate, with a push at each passed gate | the GPU, the gates |
| B. Client and feel | feel layer, senses wiring, the web preview, the force economy ("The game: force pays"), later the face and the toys | browser tests need a quiet PC or a helper computer |
| C. Research to product | paper cards, then a CPU check, then a GPU experiment of 15 to 30 minutes, then a switch (default off), then the gate tools, then default on | nothing is adopted on a CPU number |
| D. Training | a ladder of runs each night, judged by the gate tools the next day | one GPU: games first, timed benchmarks second, other physics work third, training last |
| E. Reach | the web preview on a static page; the real solver in a browser as a research item | the preview says which physics it runs |

## Phases

Times are the order of work, not promises. A gate decides when a phase ends.

| Phase | Lane A | Lanes B and E | Lanes C and D |
|---|---|---|---|
| 0 (now) | M0: measurements on Boop, the gate check, the first push | feel fix, web preview live | paper cards; CPU checks; the first training night |
| 1 | M1: the real server on the GPU solver, the game energy as a registry of laws, the spring gate, real-GPU end-to-end test, a playable build from the launcher | senses wired in; the preview follows each passing client change | GPU experiments: step-scale wake-up, energy log, one-pass detector, modal start; the night's checkpoints judged; second-order time stepping behind a switch |
| 2 | M2: tearing and healing, props and toys | impact wavefront, body sound from real impulses, pseudo-haptics tuned on the real solver | muscles and reflexes on the GPU; the moving contact reference; flesh and dent materials; motor-policy training nights |
| 3 | M3: face, mind and voice in the game; M4: polish, soak, performance, the launcher | high-resolution skin; the preview with the newest client | the learned motor system; the solver in the browser as far as it gets |
| 4 | `docs/REPORT.md` as the specification asks, then continuous improvement | | new paper rounds; a new training night for each new idea |

## The standing loop (what the orchestrator does at each wake-up)

1. Read the "Now" table of `docs/STATE.md`, the board, the job folders, the GPU state and the research-bot inbox.
2. Handle what landed: re-run the tests, read the diff, commit by explicit path after the pre-push scan, record the result with what was not verified.
3. For each lane with no session running: start the next item of that lane. A lane never waits for another lane unless they share files or the GPU.
4. GPU order: a game, a timed benchmark, other physics work, training. When the GPU is free and nothing higher waits, the training ladder runs.
5. A gate that fails: four attempts, a cross-model review after the second, then the specification's fallback as an interim state. The item stays open on the board with an owner and a next experiment.
6. After each passed gate: push. After each passing client change: rebuild and redeploy the web preview.
7. Snapshot the private notes. Update `docs/STATE.md`. Write a short digest for the owner when a phase item ends, and at least twice a day.

## What needs the owner

The build asks the owner only for things that need a person:

- a sign-in, a secret, or linking another computer;
- new spending (none is planned);
- taste: after a playable build, how Boop feels in the owner's hand. This is welcome at any time and never blocks the build.

Everything else is decided by the orchestrator and recorded in `docs/STATE.md` with its reason.

## What can stop the build, and the answer to each

| Risk | Answer |
|---|---|
| The PC restarts | long jobs resume from checkpoints; the scheduled wake-up finds cut sessions and restarts them from the state file |
| A provider quota ends in the middle of an edit | a copy of the diff, the tests, then the same task on another provider |
| The orchestrator's context fills | the state file, this roadmap, the board and the private notes hold everything a fresh context needs |
| A game needs the GPU | every GPU job yields by itself; a timing taken beside a game never counts |
| An idea fails its gate | it stays behind its switch; the failure is recorded as measured; the reframed item goes back on the board |
