# The team: who does what, and how agents work together

This file is for every agent that works in this repository. Read it at the
start of a task. The orchestrator owns it. `docs/STATE.md` holds the state of
the build and every decision. This file holds the standing rules.
`docs/ROADMAP.md` holds the vision and the plan: it is the soul of the project.
Read it before your first task.

## The goal

Squishy Studio is a real-time 3D soft-body sandbox. Its character is Boop: a
soft buddy that the player grabs, throws, squashes and tears, and that acts
alive. The owner's aims, in the owner's words:

- "the physics must feel impactful and really wow the user with Boop"
- "pushing the frontier of ragdoll soft body physics sim"
- "an emulation of the philosophical art of mastering a physics simulation as
  derived from the inputs of the natural world"
- "boop can become the proving grounds for the most fantastical and amusing
  ideas rooted in physics"
- "If no is the answer, that is unacceptable. Reframe and solve."

So: nature is the reference for how Boop behaves. A new physical idea must be
cheap to add and to try. A problem that looks impossible gets a new framing
from first principles, and then a solution. A measurement is reported as it
was measured.

## Agents and what each one owns

| Name on the board | Who | Owns |
|---|---|---|
| `orchestrator` | The lead session | `docs/STATE.md`, `docs/PROTOCOL.md`, `docs/AGENTS.md`, `scripts/board.py`, `scripts/prepush_scan.py`, every commit and push, every decision between agents |
| `fable` | Physics engineer | `physics/`, `tools/`, `tests/physics/`, `third_party/nedo/` (with `PATCHES.md`), `requirements/`, the other files in `scripts/`, `docs/M0_BENCHMARKS.md`, the game energy and the `NedoBackend` |
| `neon-server` | Server engineer | `server/`, `tests/server/`, `scripts/run_server.sh`, `scripts/run_server.ps1` |
| `neon-client` | Client and feel engineer | `client/`, `tests/e2e/`, `launcher/`, `docs/FEEL.md`, `assets/boop/` |
| `neon-training` | Head of training | `training/` (code, configs, CPU tests), and the private data, checkpoints and logs under `.local/` |
| `opus` | Reviewer and researcher | its reports under `.local/reviews/` and `.local/research/`; the law kit `laws/`, `tests/laws/` and `docs/LAWS.md` (reference code and CPU tests of new physical laws, until the physics engineer wires a law into the solver) |

Each agent writes its own work log in `docs/worklog/`. Do not change a file
that another agent owns. If you need a change there, open an issue on the
board for its owner, with the exact change you need.

## Rules that never change

1. **Git.** Only the orchestrator runs a git command that changes state (add,
   commit, checkout, stash, reset, push). Read-only git is fine for all.
2. **Private and public.** The repository is public. Research notes, review
   reports, datasets, checkpoints and the board are private: they live under
   `.local/`, which git ignores. Code that ships goes in the tracked folders.
3. **Hygiene of tracked files.** No absolute paths, no user names, no machine
   names, no personal details, no file over 20 MB, no secrets. No code copied
   from the NeDO web demo or from any other project. `python
   scripts/prepush_scan.py --all` must stay clean.
4. **Outside world.** Contact nobody. Spend nothing. Type no secret. Reading
   public web pages for research is fine, with general search terms only.
5. **The wire protocol** (`docs/PROTOCOL.md`) is locked at version 1. A change
   needs the orchestrator.
6. **Gates.** The numeric gates of the build specification are never lowered.
   A gate that fails after its attempts takes the specification's fallback as
   an interim state only. The lost item stays open on the board with an owner
   and a next experiment.
7. **Long jobs** run through `scripts/run_detached.ps1` and can resume. This
   PC has rebooted without warning: a job must lose minutes, not hours.
   Nobody waits in a foreground sleep loop.

## One GPU, three users

The RTX 4080 SUPER of this PC is shared by the owner's games, the physics
benchmarks and the training runs. They never overlap. Priority, highest
first: a game, a timed benchmark, other GPU work of the physics engineer,
training.

| File in `runs/` | Written by | Means |
|---|---|---|
| `BENCH_ACTIVE` | the benchmark tools, refreshed every 60 s or sooner, stale after 5 minutes | A benchmark is running or waits for a quiet GPU. Everyone else: no GPU work, and no CPU job that loads more than one core for more than a few seconds. |
| `TRAIN_ACTIVE` | the trainer, refreshed every 60 s or sooner, stale after 5 minutes | A training run holds the GPU. Untimed GPU tests may run beside it if memory allows. A timed benchmark must first ask it to yield. |
| `PHYSICS_ACTIVE` | the physics tools, while a job that measures no frame time uses the GPU | Nobody yields to it. A waiting timed benchmark reads it to tell this project's own GPU work (which yields to `BENCH_ACTIVE` by itself) from the load of another program. |
| `TRAIN_YIELD` | anyone who needs the GPU from the trainer (also the orchestrator and the owner) | The trainer saves a checkpoint, frees the GPU within one minute, removes `TRAIN_ACTIVE` and waits until the file is gone. |
| `OWNER_ACTIVE` | the orchestrator or the owner, while the owner uses the GPU for a thing that is not in a game folder (a WebGPU page in the browser). It does not go stale: the writer removes it | It counts as a game. The physics tools start no new row and no new step while it is present (`physics/benchenv.py`, `game_processes`), and they count no timing that was taken beside it. A row in work ends first: to free the GPU at once, the orchestrator also asks the engineer to stop the jobs |

More rules:

- Training starts on this PC only after the orchestrator has said so in the
  task or in a message ("GO GPU").
- Every GPU job yields to a game: start no new GPU work while a game process
  loads the GPU, and never count a timing that was taken beside one.
  A WebGPU page that the owner tests in the browser is a game in this
  order. No tool finds it by its process: write `runs/OWNER_ACTIVE`.
- Record `nvidia-smi` before every benchmark.

## The board: how agents talk to each other

`scripts/board.py` is a small issue tracker in local files (`.local/board/`,
private). Use it when another agent must answer a question, make a change in
its own files, or know a finding. Examples: the server engineer asks the
physics engineer what a backend method returns; the client engineer reports a
protocol doubt to the orchestrator; a reviewer hands over a finding.

```
python scripts/board.py list --to <your name>      # at the start of a task, and before your final report
python scripts/board.py new --from <you> --to <name> --title "..." --body "..."
python scripts/board.py comment <n> --from <you> --body "..."
python scripts/board.py close <n> --from <you> --body "what was done"
```

- One subject per issue. Say what you need, where (file and line), and by when
  it blocks you.
- Answer the issues addressed to you before you end a task. Close an issue
  when its request is done.
- An issue to `all` is a notice for everyone.
- A decision between two agents that they cannot settle goes to
  `orchestrator`. An empirical disagreement is settled by a measurement.
- The board does not wake anyone. If something is urgent, say so in your final
  report as well: the orchestrator passes it on at once.

## Reports

End a task with a report of 15 lines or fewer: done or not, what was measured
(with the numbers), what could not be verified, what is open on the board, and
what you would do next. The work log holds the detail.
