"""The surroundings of a timing benchmark: the ``BENCH_ACTIVE`` flag, the GPU
load of other programs and the CPU load of the host.

The GPU is shared with the desktop (hard rule 8). A frame time measured while
another program loads the GPU or the CPU is not a result: it is recorded with
the reason and measured again later. This module only reads sensors and keeps
the flag file. It decides nothing about the physics.

* ``BenchFlag`` keeps ``runs/BENCH_ACTIVE`` present and fresh while a timing
  benchmark runs. Other work on this PC starts no heavy job while the file is
  younger than five minutes.
* ``gpu_sample`` reads ``nvidia-smi``.
* ``HostLoad`` reads the total CPU load of the Windows host through one
  long-lived ``typeperf`` process (WSL interop). Load inside WSL alone does not
  show a program that runs on Windows.
* ``load_report`` puts the samples together and says if the moment is clean.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .paths import runs_dir

__all__ = ["BenchFlag", "gpu_sample", "HostLoad", "load_report", "note_baseline", "wait_until_clean",
           "CLEAN_LIMITS", "FLAG_NAME", "flag_is_fresh", "flag_wanted", "game_processes", "train_active", "UntimedFlag", "untimed_active",
           "timed_job_active"]

FLAG_NAME = "BENCH_ACTIVE"
FLAG_PERIOD = 30.0          # seconds between refreshes (the rule asks for 60 or less)
FLAG_STALE = 300.0          # an older file counts as stale

# A moment is "clean" when other programs leave the GPU and the CPU alone.
# The idle desktop of this PC uses 2.2 to 3.4 GB and 2 to 33% of the GPU
# (measured in M0 step 1). With a slicer, a chat program and a browser open it
# holds 4.2 to 4.7 GB at 7 to 8% load (M1): memory that idle programs hold is
# not load. So the memory limit sits above that, and a game is found by its
# load, by its memory (the one of M0 held 7.7 GB) and by its process.
CLEAN_LIMITS = {
    "gpu_utilization_max": 35.0,        # percent, read while this process is idle
    "gpu_other_memory_max_mib": 6000.0,  # MiB used by other programs (4300 up to tool m0-5)
    "host_cpu_max": 50.0,               # percent of all host CPUs
}

TRAIN_FLAG = "TRAIN_ACTIVE"             # written by the trainer (docs/AGENTS.md, "One GPU, three users")
# Written by the orchestrator or the owner while the owner uses the GPU for a thing that is not in a game
# folder (a WebGPU page in the browser). It counts as a game: every GPU job of this project yields to it.
# It does not go stale: the one who wrote it removes it.
OWNER_FLAG = "OWNER_ACTIVE"
OWNER_NAME = "the owner (runs/OWNER_ACTIVE)"
# A program from one of these folders that uses the GPU is a game.
GAME_FOLDERS = ("\\steamapps\\common\\", "\\world of warcraft\\", "\\epic games\\", "\\riot games\\",
                "\\ea games\\", "\\origin games\\", "\\xboxgames\\", "\\battle.net\\games\\", "\\gog galaxy\\games\\")
WINDOWS_NVIDIA_SMI = "/mnt/c/Windows/System32/nvidia-smi.exe"


class BenchFlag:
    """Keeps ``runs/BENCH_ACTIVE`` fresh while ``active`` is True.

        with BenchFlag("coarse sweep") as flag:
            flag.set(True)      # a clean timing run starts
            ...
            flag.set(False)     # waiting, or the timing is polluted anyway
    """

    def __init__(self, label: str = "", *, path: Path | None = None, period: float = FLAG_PERIOD,
                 active: bool = True):
        self.path = Path(path) if path is not None else runs_dir() / FLAG_NAME
        self.label = label
        self.period = float(period)
        self._active = bool(active)
        self._wrote = False                 # remove only a file that this object wrote
        self._keep = False
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    def _write(self):
        with self._lock:
            if self._active:
                stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(f"{stamp} pid {os.getpid()} {self.label}\n", encoding="utf-8", newline="\n")
                self._wrote = True
            elif self._wrote:
                self.path.unlink(missing_ok=True)
                self._wrote = False

    def leave(self):
        """Leave a fresh file in place at the end, for the timed job that
        follows this process (it goes stale after ``FLAG_STALE`` seconds)."""
        self._keep = True

    def _run(self):
        while not self._stop.wait(self.period):
            self._write()

    @property
    def active(self) -> bool:
        return self._active

    def set(self, active: bool):
        if bool(active) != self._active:
            self._active = bool(active)
            self._write()

    def __enter__(self):
        self._write()
        self._thread = threading.Thread(target=self._run, name="bench-flag", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        if self._keep and self._active:
            self._write()
            return False
        with self._lock:
            self._active = False
            if self._wrote:
                self.path.unlink(missing_ok=True)
                self._wrote = False
        return False


UNTIMED_FLAG = "PHYSICS_ACTIVE"          # untimed GPU work of the physics tools (see ``UntimedFlag``)


class UntimedFlag(BenchFlag):
    """Keeps ``runs/PHYSICS_ACTIVE`` fresh while a physics job that measures no frame time uses the GPU. Nobody
    yields to this file. A waiting timed job reads it: GPU load beside it is this project's own work, which
    yields to ``BENCH_ACTIVE`` by itself, and not the load of another program."""

    def __init__(self, label: str = "", *, path: Path | None = None, period: float = FLAG_PERIOD,
                 active: bool = True):
        super().__init__(label, path=Path(path) if path is not None else runs_dir() / UNTIMED_FLAG,
                         period=period, active=active)


def untimed_active(path: Path | None = None) -> bool:
    return flag_is_fresh(Path(path) if path is not None else runs_dir() / UNTIMED_FLAG)


def flag_is_fresh(path: Path | None = None, *, now: float | None = None) -> bool:
    """True when another benchmark holds a fresh flag."""
    path = Path(path) if path is not None else runs_dir() / FLAG_NAME
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
    except OSError:
        return False
    return age < FLAG_STALE


def gpu_sample() -> dict:
    """Name, memory in use (MiB), total memory (MiB) and load (%) of the GPU."""
    try:
        line = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=20, check=True,
        ).stdout.strip().splitlines()[0]
        name, used, total, load = (part.strip() for part in line.split(","))
        return {"name": name, "memory_used_mib": float(used), "memory_total_mib": float(total),
                "utilization": float(load), "line": f"{name}, {used} MiB, {total} MiB, {load} %"}
    except Exception as error:
        return {"name": None, "memory_used_mib": None, "memory_total_mib": None, "utilization": None,
                "line": f"nvidia-smi failed: {type(error).__name__}"}


def owner_active(path: Path | None = None) -> bool:
    """True while ``runs/OWNER_ACTIVE`` is present: the owner uses the GPU."""
    return (Path(path) if path is not None else runs_dir() / OWNER_FLAG).exists()


def game_processes() -> list:
    """The GPU programs of the Windows host that are games (by their folder),
    and the owner's flag ``runs/OWNER_ACTIVE`` as one more name. No program
    is listed when the list cannot be read (no WSL interop): the load and
    memory limits still stand then."""
    games = [OWNER_NAME] if owner_active() else []
    program = WINDOWS_NVIDIA_SMI if os.path.exists(WINDOWS_NVIDIA_SMI) else "nvidia-smi"
    try:
        lines = subprocess.run([program, "--query-compute-apps=name", "--format=csv,noheader"],
                               capture_output=True, text=True, timeout=20, check=True).stdout.splitlines()
    except Exception:
        return games
    for line in lines:
        name = line.strip()
        if any(folder in name.lower() for folder in GAME_FOLDERS):
            games.append(name.replace("\\", "/").rsplit("/", 1)[-1])
    return sorted(set(games))


def train_active(path: Path | None = None) -> bool:
    """True while a training run holds the GPU (a fresh ``runs/TRAIN_ACTIVE``)."""
    return flag_is_fresh(Path(path) if path is not None else runs_dir() / TRAIN_FLAG)


class HostLoad:
    """Total CPU load of the Windows host, sampled every ``interval`` seconds
    by one ``typeperf`` process. ``latest()`` is None when the sensor is not
    there (no WSL interop, not on Windows): that is recorded, not hidden."""

    COUNTER = r"\Processor(_Total)\% Processor Time"

    def __init__(self, interval: int = 2, keep: int = 600):
        self.interval = int(interval)
        self.keep = int(keep)
        self.samples: list[tuple[float, float]] = []      # (monotonic time, percent)
        self._process = None
        self._thread = None
        self._lock = threading.Lock()

    @staticmethod
    def _program():
        return shutil.which("typeperf.exe") or (
            "/mnt/c/Windows/System32/typeperf.exe" if os.path.exists("/mnt/c/Windows/System32/typeperf.exe") else None)

    def start(self):
        program = self._program()
        if program is None or self._process is not None:
            return self
        try:
            self._process = subprocess.Popen([program, self.COUNTER, "-si", str(self.interval)],
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                             stdin=subprocess.DEVNULL, text=True, errors="replace")
        except OSError:
            self._process = None
            return self
        self._thread = threading.Thread(target=self._read, name="host-load", daemon=True)
        self._thread.start()
        return self

    def _read(self):
        for line in self._process.stdout:
            parts = line.strip().split(",")
            if len(parts) != 2:
                continue
            try:
                value = float(parts[1].strip().strip('"'))
            except ValueError:
                continue                                   # the header line (it holds the machine name)
            with self._lock:
                self.samples.append((time.monotonic(), value))
                del self.samples[:-self.keep]

    def latest(self):
        with self._lock:
            return self.samples[-1][1] if self.samples else None

    def window(self, seconds: float) -> dict:
        """Mean and maximum over the last ``seconds``."""
        limit = time.monotonic() - float(seconds)
        with self._lock:
            values = [v for t, v in self.samples if t >= limit]
        if not values:
            return {"samples": 0, "mean": None, "max": None}
        return {"samples": len(values), "mean": sum(values) / len(values), "max": max(values)}

    def stop(self):
        if self._process is not None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False


def _loadavg():
    try:
        return os.getloadavg()[0]
    except OSError:
        return None


_BASELINE = {"other_memory_mib": None}


def note_baseline(force: bool = False):
    """Remember the GPU memory that other programs hold. Call it before this
    process makes its CUDA context: after that, ``nvidia-smi`` cannot tell this
    process from the others (WSL shows no per-process figure)."""
    if _BASELINE["other_memory_mib"] is None or force:
        _BASELINE["other_memory_mib"] = gpu_sample()["memory_used_mib"]
    return _BASELINE["other_memory_mib"]


def load_report(*, other_memory_mib: float | None = None, host: HostLoad | None = None, host_window: float = 6.0,
                limits: dict | None = None, games: list | None = None) -> dict:
    """One reading of the surroundings. Call it while this process is idle on
    the GPU (the load figure of ``nvidia-smi`` is an average over about a
    second, so the caller waits first).

    other_memory_mib: GPU memory that other programs hold. Default: the value
    of ``note_baseline`` (read before this process touched the GPU), or the
    total in use now when no baseline exists.
    """
    limits = {**CLEAN_LIMITS, **(limits or {})}
    gpu = gpu_sample()
    cpu = host.window(host_window) if host is not None else {"samples": 0, "mean": None, "max": None}
    other = other_memory_mib if other_memory_mib is not None else _BASELINE["other_memory_mib"]
    if other is None:
        other = gpu["memory_used_mib"]
    reasons = []
    if gpu["utilization"] is None or other is None:
        reasons.append("no GPU reading")
    else:
        if gpu["utilization"] > limits["gpu_utilization_max"]:
            reasons.append(f"GPU load {gpu['utilization']:.0f}% from other programs")
        if other > limits["gpu_other_memory_max_mib"]:
            reasons.append(f"other programs hold {other:.0f} MiB of GPU memory")
    if cpu["mean"] is not None and cpu["mean"] > limits["host_cpu_max"]:
        reasons.append(f"host CPU load {cpu['mean']:.0f}%")
    games = game_processes() if games is None else list(games)
    if games:
        reasons.append(f"a game uses the GPU ({', '.join(games)})")
    return {"games": games, "gpu": gpu["line"], "gpu_utilization": gpu["utilization"], "gpu_memory_used_mib": gpu["memory_used_mib"],
            "gpu_other_memory_mib": other, "host_cpu_mean": cpu["mean"], "host_cpu_max": cpu["max"],
            "host_cpu_samples": cpu["samples"], "wsl_loadavg": _loadavg(), "clean": not reasons,
            "reasons": reasons}


CPU_REASON = "host CPU load"
FLAG_SETTLE = 20.0          # seconds: the trainer polls the flag every 15 s


def flag_wanted(report: dict, training: bool) -> bool:
    """Must a waiting timed job hold ``BENCH_ACTIVE`` at this reading?

    No while the host CPU is the only reason for the wait: the trainer does
    not load the host CPU, so it may use the GPU until the CPU is quiet. GPU
    load beside a loud CPU counts as the trainer's while ``TRAIN_ACTIVE`` is
    fresh (``training``; the caller also gives True for untimed work of the
    physics tools, ``PHYSICS_ACTIVE``). A game, or GPU load of another
    program, keeps the flag."""
    reasons = report.get("reasons", [])
    if report.get("games") or not any(reason.startswith(CPU_REASON) for reason in reasons):
        return True
    others = [reason for reason in reasons if not reason.startswith(CPU_REASON)]
    return bool(others) and not training


def timed_job_active(path: Path | None = None) -> bool:
    """True while a timed benchmark holds a fresh ``runs/BENCH_ACTIVE``. Work that measures no frame time asks
    this (it holds no flag of its own)."""
    return flag_is_fresh(Path(path) if path is not None else runs_dir() / FLAG_NAME)


def wait_until_clean(*, host: HostLoad | None = None, timeout: float = 0.0, poll: float = 20.0, needed: int = 3,
                     log=None, sleep=time.sleep, report=None, share_with_training: bool = False,
                     flag: BenchFlag | None = None, settle: float = FLAG_SETTLE) -> dict:
    """Wait until ``needed`` readings in a row are clean, at most ``timeout``
    seconds. Returns the last reading, with ``waited`` seconds. A timeout of 0
    takes one reading and returns.

    share_with_training: for work that measures no frame time. Its results do
    not depend on the load of the GPU or of the host, so it runs beside the
    training and beside other untimed work (a job of another session that
    writes no flag is such work). It waits for two things only: a game (the
    owner plays) and a timed benchmark (``runs/BENCH_ACTIVE``). A timed job
    leaves it False.

    flag: the ``BenchFlag`` of a timed job. The job holds ``runs/BENCH_ACTIVE``
    while it waits (the trainer yields to that file), but not while the host
    CPU is the only reason for the wait (``flag_wanted``). When the CPU is
    quiet the job takes the flag again, and the wait ends only after the flag
    was held for ``settle`` seconds and ``needed`` readings in a row were
    clean, each with a new reading of the CPU. On a clean return the flag is
    held.

    Use it only in a process that has no CUDA context yet: every reading takes
    the GPU memory in use as memory of other programs."""
    started = time.monotonic()
    streak = 0
    held_since = started if flag is not None and flag.active else None
    read = report or (lambda: load_report(other_memory_mib=gpu_sample()["memory_used_mib"], host=host))
    while True:
        report = read()
        if share_with_training and not report["clean"] and not report.get("games"):
            rest = [reason for reason in report["reasons"] if not reason.startswith(CPU_REASON)]
            if train_active():
                report = {**report, "clean": True, "shared_with_training": True}
            elif not rest:
                report = {**report, "clean": True, "host_cpu_ignored": True}
            else:
                report = {**report, "clean": True, "shared_with_other_load": rest}
        if share_with_training and timed_job_active():
            # A timed benchmark comes before other physics work: wait until its flag is gone.
            report = {**report, "clean": False,
                      "reasons": [*report.get("reasons", []), "a timed benchmark holds the GPU"]}
        now = time.monotonic()
        if flag is not None and timeout > 0:
            wanted = flag_wanted(report, train_active() or untimed_active())
            if wanted != flag.active:
                flag.set(wanted)
                held_since = now if wanted else None
                if log is not None:
                    log("BENCH_ACTIVE taken: the host CPU is quiet" if wanted
                        else "BENCH_ACTIVE released: only the host CPU is loud, the trainer may use the GPU")
        streak = streak + 1 if report["clean"] else 0
        report["waited"] = round(now - started, 1)
        settled = flag is None or timeout <= 0 or (held_since is not None and now - held_since >= settle)
        if (streak >= needed and settled) or timeout <= 0 or now - started >= timeout:
            return report
        if log is not None and streak == 0:
            log(f"waiting for a clean GPU: {'; '.join(report['reasons'])}")
        sleep(poll if streak == 0 else 2.0)
