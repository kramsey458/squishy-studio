"""Unattended overnight training ladder for Squishy Studio.

Runs a sequence of resumable training / data-generation stages defined in a
YAML ladder file (for example ``training/configs/night_1.yaml``), obeying every
shared-GPU rule from ``docs/AGENTS.md``:

  - Parent supervisor stays 100% CPU-only (zero CUDA context).
  - Waits quietly on CPU before every stage (and after every yield) until
    ``runs/BENCH_ACTIVE``, ``runs/TRAIN_YIELD``, and other GPU processes (games)
    are clear for ``required_clean_polls`` consecutive checks.
  - Child stages run with ``--exit-on-yield`` so yielding to a game or
    benchmark saves an atomic checkpoint, clears ``runs/TRAIN_ACTIVE``, and
    exits with code 13 — releasing 100% of VRAM. When the GPU is quiet again,
    the supervisor automatically relaunches the stage from its checkpoint.
  - A failed stage is recorded in ``state.json`` and ``SUMMARY.md`` and never
    blocks the next stage.
  - Rewrites ``<summary_dir>/SUMMARY.md`` atomically after every stage and
    yield, with a clear ``accepted by the M0 gate tools: not yet run`` line
    until Fable's M0 gate tools have judged the checkpoint.
"""
from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Callable, Sequence

import yaml

from physics import paths as project_paths

from .core.config import PlanAConfig
from .core.neighbor import GoodNeighborWatchdog, NeighborPolicy
from .plan_a.run import EXIT_BENCH_ACTIVE, EXIT_YIELDED


@dataclass
class StageSpec:
    id: str
    title: str
    config: str
    mode: str
    time_budget_minutes: float = 30.0
    description: str = ""
    full_scenarios: bool = False
    states_per_preset: int | None = None
    episodes_per_preset: int | None = None
    max_steps: int | None = None
    init_checkpoint: str | None = None


@dataclass
class LadderConfig:
    name: str
    summary_dir: str
    stages: list[StageSpec]
    stop_by_local: str | None = None
    neighbor: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_yaml(cls, path: str | Path) -> "LadderConfig":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        stages = [
            StageSpec(
                id=str(s["id"]),
                title=str(s.get("title", s["id"])),
                config=str(s["config"]),
                mode=str(s.get("mode", "all")),
                time_budget_minutes=float(s.get("time_budget_minutes", 30.0)),
                description=str(s.get("description", "")),
                full_scenarios=bool(s.get("full_scenarios", False)),
                states_per_preset=s.get("states_per_preset"),
                episodes_per_preset=s.get("episodes_per_preset"),
                max_steps=s.get("max_steps"),
                init_checkpoint=s.get("init_checkpoint"),
            )
            for s in (raw.get("stages") or [])
        ]
        if not stages:
            raise ValueError(f"ladder {path} defines no stages")
        return cls(
            name=str(raw.get("name", "night")),
            summary_dir=str(raw.get("summary_dir", ".local/training/night_1")),
            stages=stages,
            stop_by_local=raw.get("stop_by_local"),
            neighbor=dict(raw.get("neighbor") or {}),
        )


@dataclass
class StageExecResult:
    exit_code: int
    error: str = ""


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _resolve_repo_path(raw: str, repo_root: Path, cache_root: Path) -> Path:
    text = str(raw)
    if text.startswith("$SQUISHY_CACHE/"):
        return cache_root / text[len("$SQUISHY_CACHE/"):]
    p = Path(text).expanduser()
    return p if p.is_absolute() else (repo_root / p)


def _display_path(path: Path, repo_root: Path, cache_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        pass
    try:
        return "$SQUISHY_CACHE/" + path.resolve().relative_to(cache_root.resolve()).as_posix()
    except ValueError:
        return path.name


def compute_deadline_epoch(stop_by_local: str | None, *, now_dt: datetime | None = None) -> float | None:
    """Compute the Unix timestamp for the next occurrence of local ``HH:MM``."""
    if not stop_by_local:
        return None
    parts = str(stop_by_local).strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"stop_by_local must be HH:MM, got {stop_by_local!r}")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"invalid stop_by_local time {stop_by_local!r}")
    now = now_dt or datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target = target + timedelta(days=1)
    return target.timestamp()


def _format_duration(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h > 0:
        return f"{h}h {m:02d}m {sec:02d}s"
    if m > 0:
        return f"{m}m {sec:02d}s"
    return f"{sec}s"


def _read_stage_artifacts(stage: StageSpec, repo_root: Path, cache_root: Path) -> dict[str, Any]:
    """Harvest loss endpoints, held-out eval, dataset counts, checkpoint & M0 gate status."""
    info: dict[str, Any] = {
        "steps_completed": None,
        "loss_start": None,
        "loss_end": None,
        "l_energy_start": None,
        "l_energy_end": None,
        "rms_start_mm": None,
        "rms_end_mm": None,
        "cos_desc_end": None,
        "held_out": {},
        "dataset_states": None,
        "episodes_count": None,
        "checkpoint_path": None,
        "m0_gate_status": "not yet run",
    }
    cfg_path = _resolve_repo_path(stage.config, repo_root, cache_root)
    if not cfg_path.is_file():
        return info
    cfg = PlanAConfig.from_yaml(cfg_path)
    out_dir = _resolve_repo_path(cfg.paths.get("output_dir", ".local/training/runs/plan_a_v1"), repo_root, cache_root)
    ds_dir = _resolve_repo_path(cfg.paths.get("dataset_dir", "$SQUISHY_CACHE/datasets/plan_a_v1"), repo_root, cache_root)
    ep_dir = _resolve_repo_path(cfg.paths.get("episodes_dir", "$SQUISHY_CACHE/datasets/boop_episodes_v1"), repo_root, cache_root)

    if stage.mode in ("generate", "all"):
        manifest = ds_dir / "manifest.json"
        if manifest.is_file():
            try:
                m = json.loads(manifest.read_text(encoding="utf-8"))
                info["dataset_states"] = int(m.get("total_states", 0))
            except Exception:
                pass

    if stage.mode == "episodes":
        manifest = ep_dir / "manifest.json"
        if manifest.is_file():
            try:
                m = json.loads(manifest.read_text(encoding="utf-8"))
                info["episodes_count"] = int(m.get("total_episodes", 0))
                info["dataset_states"] = int(m.get("total_frames", 0))
            except Exception:
                pass

    if stage.mode in ("train", "all"):
        log_path = out_dir / "train_log.jsonl"
        if log_path.is_file():
            rows = []
            for ln in log_path.read_text(encoding="utf-8").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rows.append(json.loads(ln))
                except json.JSONDecodeError:
                    continue
            if rows:
                first, last = rows[0], rows[-1]
                info["steps_completed"] = int(last.get("step", len(rows)))
                info["loss_start"] = first.get("loss")
                info["loss_end"] = last.get("loss")
                info["l_energy_start"] = first.get("l_energy")
                info["l_energy_end"] = last.get("l_energy")
                info["rms_start_mm"] = first.get("rms_mm")
                info["rms_end_mm"] = last.get("rms_mm")
                info["cos_desc_end"] = last.get("cos_desc")

        eval_path = out_dir / "held_out_eval.json"
        if eval_path.is_file():
            try:
                ev = json.loads(eval_path.read_text(encoding="utf-8"))
                info["held_out"] = dict(ev.get("metrics") or {})
            except Exception:
                pass

        best_ckpt = out_dir / "best_inference.pt"
        if best_ckpt.is_file():
            info["checkpoint_path"] = _display_path(best_ckpt, repo_root, cache_root)

        gates_path = out_dir / "eval_gates.json"
        if gates_path.is_file():
            try:
                gr = json.loads(gates_path.read_text(encoding="utf-8"))
                passed = bool(gr.get("all_passed"))
                info["m0_gate_status"] = (
                    f"{'PASS' if passed else 'FAIL'} ({_display_path(gates_path, repo_root, cache_root)})"
                )
            except Exception:
                pass

    return info


def build_stage_command(
    stage: StageSpec,
    *,
    device: str | None = None,
    max_wall_seconds: float | None = None,
    python_exe: str = sys.executable,
) -> list[str]:
    cmd = [
        python_exe, "-m", "training.plan_a.run",
        "--config", stage.config,
        "--mode", stage.mode,
        "--exit-on-yield",
    ]
    if device:
        cmd.extend(["--device", device])
    if stage.full_scenarios:
        cmd.append("--full-scenarios")
    if stage.states_per_preset is not None:
        cmd.extend(["--states-per-preset", str(int(stage.states_per_preset))])
    if stage.episodes_per_preset is not None:
        cmd.extend(["--episodes-per-preset", str(int(stage.episodes_per_preset))])
    if stage.max_steps is not None:
        cmd.extend(["--max-steps", str(int(stage.max_steps))])
    if stage.init_checkpoint:
        cmd.extend(["--init-checkpoint", stage.init_checkpoint])
    if max_wall_seconds is not None:
        cmd.extend(["--max-wall-seconds", f"{max(1.0, float(max_wall_seconds)):.1f}"])
    return cmd


_WARP_NOISE_PATTERNS = (
    re.compile(r"^Warp\s+\S+\s+initialized:?$"),
    re.compile(r"^CUDA Toolkit\s+"),
    re.compile(r"^Devices:?$"),
    re.compile(r'^"(?:cpu|cuda:\d+)"\s*:'),
    re.compile(r"^Kernel cache:?$"),
    re.compile(r".*/kernels/warp/"),
    re.compile(r"^Module\s+\S+\s+\S+\s+load on device\s+"),
)
_TRACEBACK_HEADER = "Traceback (most recent call last):"
_TRACEBACK_FILE_RE = re.compile(r'^File\s+"([^"]+)",\s+line\s+(\d+),\s+in\s+(.+)$')
_EXCEPTION_LINE_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Interrupt|Exit)(?:\s*:|$)"
)


def _is_warp_noise(line: str) -> bool:
    s = line.strip()
    return any(pat.match(s) for pat in _WARP_NOISE_PATTERNS)


def extract_stage_error(lines: Sequence[str], exit_code: int) -> str:
    """Extract the real exception from stage stdout/stderr, ignoring trailing Warp load noise."""
    cleaned = [ln.rstrip("\r\n") for ln in lines if ln and ln.strip()]
    if not cleaned:
        return f"exit code {exit_code}"

    # 1. Prefer the last Python traceback block and its exception line (even if buffered stdout
    #    such as Warp module-load lines flushed after stderr).
    tb_indices = [i for i, ln in enumerate(cleaned) if _TRACEBACK_HEADER in ln]
    if tb_indices:
        start = tb_indices[-1]
        last_frame: str | None = None
        exc_line: str | None = None
        fallback_non_indented: str | None = None
        for ln in cleaned[start + 1 :]:
            s = ln.strip()
            if _is_warp_noise(s):
                if exc_line is not None:
                    break
                continue
            m = _TRACEBACK_FILE_RE.match(s)
            if m:
                fname = Path(m.group(1)).name
                last_frame = f"{fname}:{m.group(2)} ({m.group(3)})"
                continue
            if _EXCEPTION_LINE_RE.match(s):
                exc_line = s
                break
            if not ln[0].isspace() and fallback_non_indented is None and not set(s).issubset({"~", "^"}):
                fallback_non_indented = s
        if exc_line is None:
            exc_line = fallback_non_indented
        if exc_line:
            return f"{last_frame} | {exc_line}" if last_frame else exc_line

    # 2. Fallback: look backwards for an explicit exception or error marker.
    for ln in reversed(cleaned):
        s = ln.strip()
        if _EXCEPTION_LINE_RE.match(s) or s.startswith(("[ERROR]", "[FATAL]", "[REFUSED]")):
            return s

    # 3. Fallback: last non-boilerplate lines.
    non_noise = [ln.strip() for ln in cleaned if not _is_warp_noise(ln)]
    if non_noise:
        return " | ".join(non_noise[-3:])
    return f"exit code {exit_code}"


def _default_subprocess_runner(
    stage: StageSpec,
    *,
    repo_root: Path,
    device: str | None,
    max_wall_seconds: float | None,
) -> StageExecResult:
    cmd = build_stage_command(stage, device=device, max_wall_seconds=max_wall_seconds)
    tail: deque[str] = deque(maxlen=200)
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        cmd,
        cwd=repo_root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        errors="replace",
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        print(line, end="", flush=True)
        if line.strip():
            tail.append(line.rstrip("\r\n"))
    rc = int(proc.wait())
    err_tail = ""
    if rc not in (0, EXIT_YIELDED, EXIT_BENCH_ACTIVE):
        err_tail = extract_stage_error(list(tail), rc)
    return StageExecResult(exit_code=rc, error=err_tail)


def render_summary_markdown(ladder: LadderConfig, state: dict[str, Any]) -> str:
    """Render the morning summary markdown report."""
    lines: list[str] = []
    stages_state = state.get("stages", {})
    counts = {"done": 0, "failed": 0, "running": 0, "pending": 0, "skipped_deadline": 0, "stopped": 0}
    for s in ladder.stages:
        st = stages_state.get(s.id, {}).get("status", "pending")
        counts[st] = counts.get(st, 0) + 1

    lines.append(f"# Overnight Training Summary — `{ladder.name}`")
    lines.append("")
    lines.append(f"- **Started (UTC):** `{state.get('started_utc', 'unknown')}`")
    lines.append(f"- **Last updated (UTC):** `{state.get('updated_utc', 'unknown')}`")
    lines.append(f"- **Local stop-by target:** `{ladder.stop_by_local or 'none'}`")
    lines.append(
        f"- **Stage counts:** `{counts['done']}` done, `{counts['failed']}` failed, "
        f"`{counts['running']}` running, `{counts['pending']}` pending, "
        f"`{counts['skipped_deadline']}` skipped (deadline)"
    )
    if state.get("stopped_reason"):
        lines.append(f"- **Stop note:** {state['stopped_reason']}")
    lines.append("")
    lines.append("## Stage Overview")
    lines.append("")
    lines.append("| # | Stage | Status | Elapsed / Budget | Loss (start -> end) | Held-out RMS | Checkpoint | M0 Gates |")
    lines.append("|---:|---|---|---|---|---|---|---|")

    for idx, spec in enumerate(ladder.stages, 1):
        rec = stages_state.get(spec.id, {})
        st = rec.get("status", "pending")
        elapsed = _format_duration(float(rec.get("elapsed_seconds", 0.0)))
        budget = f"{spec.time_budget_minutes:.0f}m"
        if rec.get("loss_start") is not None and rec.get("loss_end") is not None:
            loss_str = f"{rec['loss_start']:.4f} -> {rec['loss_end']:.4f}"
        elif rec.get("episodes_count") is not None:
            loss_str = f"{rec['episodes_count']} eps ({rec.get('dataset_states', 0)} frames)"
        elif rec.get("dataset_states") is not None:
            loss_str = f"{rec['dataset_states']} states"
        else:
            loss_str = "n/a"
        ho = rec.get("held_out") or {}
        ho_str = f"{ho['val_rms_mm']:.2f} mm" if "val_rms_mm" in ho else "n/a"
        ckpt_str = f"`{rec['checkpoint_path']}`" if rec.get("checkpoint_path") else "none"
        gate_str = rec.get("m0_gate_status", "not yet run")
        lines.append(f"| {idx} | {spec.title} | **{st}** | {elapsed} / {budget} | {loss_str} | {ho_str} | {ckpt_str} | {gate_str} |")

    lines.append("")
    lines.append("## Stage Details")
    lines.append("")

    for idx, spec in enumerate(ladder.stages, 1):
        rec = stages_state.get(spec.id, {})
        st = rec.get("status", "pending")
        lines.append(f"### {idx}. {spec.title} (`{spec.id}`)")
        lines.append("")
        lines.append(f"- **What ran:** `{spec.config}` (`--mode {spec.mode}`)"
                     + (f" — {spec.description}" if spec.description else ""))
        lines.append(
            f"- **Status & duration:** `{st}` | elapsed `{_format_duration(float(rec.get('elapsed_seconds', 0.0)))}` "
            f"(budget `{spec.time_budget_minutes:.0f}m`, attempts `{rec.get('attempts', 0)}`, yields `{rec.get('yields', 0)}`)"
        )
        if rec.get("error"):
            lines.append(f"- **Error:** `{rec['error']}`")

        if rec.get("loss_start") is not None and rec.get("loss_end") is not None:
            e_str = ""
            if rec.get("l_energy_start") is not None and rec.get("l_energy_end") is not None:
                e_str = f", `l_energy`: `{rec['l_energy_start']:.4f} -> {rec['l_energy_end']:.4f}`"
            r_str = ""
            if rec.get("rms_start_mm") is not None and rec.get("rms_end_mm") is not None:
                r_str = f", train `rms_mm`: `{rec['rms_start_mm']:.2f} -> {rec['rms_end_mm']:.2f} mm`"
            c_str = f", `cos_desc`: `{rec['cos_desc_end']:.3f}`" if rec.get("cos_desc_end") is not None else ""
            lines.append(
                f"- **Loss curve endpoints ({rec.get('steps_completed', '?')} steps):** "
                f"`loss`: `{rec['loss_start']:.4f} -> {rec['loss_end']:.4f}`{e_str}{r_str}{c_str}"
            )
        elif rec.get("episodes_count") is not None:
            lines.append(
                f"- **Episode bank output:** `{rec['episodes_count']}` episodes, "
                f"`{rec.get('dataset_states', 0)}` 60 Hz frames"
            )
        elif rec.get("dataset_states") is not None:
            lines.append(f"- **State bank output:** `{rec['dataset_states']}` converged `K_ref` states")
        else:
            lines.append("- **Loss curve endpoints:** none recorded")

        ho = rec.get("held_out") or {}
        if ho:
            per_mat = [
                f"{k.replace('val_rms_mm_', '')}={v:.2f} mm"
                for k, v in sorted(ho.items())
                if k.startswith("val_rms_mm_")
            ]
            mat_part = f" ({', '.join(per_mat)})" if per_mat else ""
            lines.append(
                f"- **Held-out numbers ({int(ho.get('val_states', 0))} states):** "
                f"mean RMS `{ho.get('val_rms_mm', float('nan')):.2f} mm`, "
                f"max RMS `{ho.get('val_max_rms_mm', float('nan')):.2f} mm`, "
                f"<=3 mm `{ho.get('val_pct_le_3mm', float('nan')):.1f}%`, "
                f"`l_energy={ho.get('val_l_energy', float('nan')):.4f}`, "
                f"`cos_desc={ho.get('val_cos_desc', float('nan')):.3f}`{mat_part}"
            )
        else:
            lines.append("- **Held-out numbers:** none (data/episode stage or not yet evaluated)")

        ckpt = rec.get("checkpoint_path") or "none"
        lines.append(f"- **Checkpoint path:** `{ckpt}`")
        lines.append(f"- **accepted by the M0 gate tools:** {rec.get('m0_gate_status', 'not yet run')}")
        lines.append("")

    return "\n".join(lines) + "\n"


class NightLadderRunner:
    """Resumable, GPU-citizen overnight stage runner."""

    def __init__(
        self,
        ladder: LadderConfig,
        *,
        repo_root: Path | None = None,
        cache_root: Path | None = None,
        runs_dir: Path | None = None,
        device: str | None = None,
        watchdog: GoodNeighborWatchdog | None = None,
        stage_runner: Callable[..., StageExecResult] | None = None,
        now_fn: Callable[[], float] = time.time,
        monotonic_fn: Callable[[], float] = time.monotonic,
        log_fn: Callable[[str], None] = lambda msg: print(msg, flush=True),
    ):
        self.ladder = ladder
        self.repo_root = Path(repo_root) if repo_root is not None else project_paths.repo_root()
        self.cache_root = Path(cache_root) if cache_root is not None else project_paths.cache_dir()
        self.runs_dir = Path(runs_dir) if runs_dir is not None else project_paths.runs_dir()
        self.device = device
        self.stage_runner = stage_runner or _default_subprocess_runner
        self.now_fn = now_fn
        self.monotonic_fn = monotonic_fn
        self.log_fn = log_fn

        self.summary_dir = _resolve_repo_path(ladder.summary_dir, self.repo_root, self.cache_root)
        self.summary_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.summary_dir / "state.json"
        self.summary_path = self.summary_dir / "SUMMARY.md"
        self.stop_flag_path = self.runs_dir / "TRAIN_STOP"

        if watchdog is not None:
            self.watchdog = watchdog
        else:
            nb = ladder.neighbor
            use_smi = bool(nb.get("check_nvidia_smi", True)) and (device != "cpu")
            policy = NeighborPolicy(
                runs_dir=self.runs_dir,
                bench_stale_seconds=float(nb.get("bench_stale_seconds", 300.0)),
                train_refresh_seconds=float(nb.get("train_refresh_seconds", 30.0)),
                poll_interval_seconds=float(nb.get("poll_interval_seconds", 15.0)),
                clean_poll_interval_seconds=float(nb.get("clean_poll_interval_seconds", 2.0)),
                required_clean_polls=int(nb.get("required_clean_polls", 3)),
                other_gpu_mem_limit_mib=float(nb.get("other_gpu_mem_limit_mib", 4300.0)),
                idle_gpu_util_limit_pct=float(nb.get("idle_gpu_util_limit_pct", 35.0)),
                check_nvidia_smi=use_smi,
            )
            self.watchdog = GoodNeighborWatchdog(policy, label=f"night:{ladder.name}", log_fn=log_fn)

    def _load_or_init_state(self, *, reset: bool = False) -> dict[str, Any]:
        if not reset and self.state_path.is_file():
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            if self.ladder.stop_by_local:
                old_dl = state.get("deadline_epoch")
                if old_dl is None or float(old_dl) <= float(self.now_fn()):
                    now_dt = datetime.fromtimestamp(self.now_fn())
                    state["deadline_epoch"] = compute_deadline_epoch(self.ladder.stop_by_local, now_dt=now_dt)
                    state["stop_by_local"] = self.ladder.stop_by_local
        else:
            now_dt = datetime.fromtimestamp(self.now_fn())
            deadline_epoch = compute_deadline_epoch(self.ladder.stop_by_local, now_dt=now_dt)
            state = {
                "ladder_name": self.ladder.name,
                "started_utc": _utc_now(),
                "updated_utc": _utc_now(),
                "stop_by_local": self.ladder.stop_by_local,
                "deadline_epoch": deadline_epoch,
                "stopped_reason": None,
                "stages": {},
            }
        stages_map = state.setdefault("stages", {})
        for spec in self.ladder.stages:
            stages_map.setdefault(spec.id, {
                "status": "pending",
                "attempts": 0,
                "yields": 0,
                "elapsed_seconds": 0.0,
                "exit_code": None,
                "error": "",
                "m0_gate_status": "not yet run",
            })
        return state

    def _save_state_and_summary(self, state: dict[str, Any]) -> None:
        state["updated_utc"] = _utc_now()
        tmp_s = self.state_path.with_name(self.state_path.name + ".tmp")
        tmp_s.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp_s, self.state_path)

        md = render_summary_markdown(self.ladder, state)
        tmp_m = self.summary_path.with_name(self.summary_path.name + ".tmp")
        tmp_m.write_text(md, encoding="utf-8", newline="\n")
        os.replace(tmp_m, self.summary_path)

    def _remaining_before_deadline(self, state: dict[str, Any]) -> float | None:
        dl = state.get("deadline_epoch")
        if dl is None:
            return None
        return float(dl) - float(self.now_fn())

    def run(self, *, reset: bool = False, retry_failed: bool = False) -> dict[str, Any]:
        state = self._load_or_init_state(reset=reset)
        state["stopped_reason"] = None
        self._save_state_and_summary(state)

        for spec in self.ladder.stages:
            rec = state["stages"][spec.id]
            if rec["status"] == "done":
                self.log_fn(f"[night] skip completed stage {spec.id}")
                continue
            if rec["status"] == "failed" and not retry_failed:
                self.log_fn(f"[night] skip previously failed stage {spec.id}")
                continue

            if self.stop_flag_path.exists():
                state["stopped_reason"] = f"clean stop requested via {self.stop_flag_path.name}"
                self.log_fn(f"[night] {state['stopped_reason']}; stopping ladder cleanly")
                self._save_state_and_summary(state)
                break

            rem_global = self._remaining_before_deadline(state)
            if rem_global is not None and rem_global < 30.0:
                rec["status"] = "skipped_deadline"
                self.log_fn(f"[night] local stop-by deadline reached; skipping {spec.id}")
                self._save_state_and_summary(state)
                continue

            # Loop so a stage that yields to a game/benchmark waits on CPU and automatically resumes
            while True:
                if self.stop_flag_path.exists():
                    state["stopped_reason"] = f"clean stop requested via {self.stop_flag_path.name}"
                    self._save_state_and_summary(state)
                    return state

                rem_global = self._remaining_before_deadline(state)
                if rem_global is not None and rem_global < 30.0:
                    rec["status"] = "skipped_deadline"
                    self._save_state_and_summary(state)
                    break

                wait_deadline = (
                    (self.monotonic_fn() + rem_global) if rem_global is not None else None
                )
                clear = self.watchdog.wait_until_clear(has_context=False, deadline_monotonic=wait_deadline)
                if not clear:
                    rec["status"] = "skipped_deadline"
                    self.log_fn(f"[night] deadline expired while waiting for quiet GPU before {spec.id}")
                    self._save_state_and_summary(state)
                    break

                if self.stop_flag_path.exists():
                    state["stopped_reason"] = f"clean stop requested via {self.stop_flag_path.name}"
                    self._save_state_and_summary(state)
                    return state

                stage_budget_s = max(60.0, spec.time_budget_minutes * 60.0 - float(rec.get("elapsed_seconds", 0.0)))
                rem_global = self._remaining_before_deadline(state)
                if rem_global is not None:
                    stage_budget_s = min(stage_budget_s, max(30.0, rem_global))

                rec["status"] = "running"
                rec["attempts"] = int(rec.get("attempts", 0)) + 1
                rec.setdefault("started_utc", _utc_now())
                self._save_state_and_summary(state)
                self.log_fn(
                    f"[night] starting {spec.id} (attempt #{rec['attempts']}, budget {stage_budget_s / 60.0:.1f}m)"
                )

                t0 = self.monotonic_fn()
                try:
                    res = self.stage_runner(
                        spec,
                        repo_root=self.repo_root,
                        device=self.device,
                        max_wall_seconds=stage_budget_s,
                    )
                except Exception as exc:
                    res = StageExecResult(exit_code=1, error=f"{type(exc).__name__}: {exc}")
                dt = max(0.0, self.monotonic_fn() - t0)
                rec["elapsed_seconds"] = round(float(rec.get("elapsed_seconds", 0.0)) + dt, 2)
                rec["exit_code"] = int(res.exit_code)

                artifacts = _read_stage_artifacts(spec, self.repo_root, self.cache_root)
                rec.update(artifacts)

                if res.exit_code in (EXIT_YIELDED, EXIT_BENCH_ACTIVE):
                    rec["yields"] = int(rec.get("yields", 0)) + 1
                    rec["status"] = "running"
                    self.log_fn(
                        f"[night] stage {spec.id} yielded (code={res.exit_code}, yields={rec['yields']}); "
                        f"waiting for quiet GPU to auto-resume"
                    )
                    self._save_state_and_summary(state)
                    continue

                if res.exit_code == 0:
                    rec["status"] = "done"
                    rec["error"] = ""
                    rec["finished_utc"] = _utc_now()
                    self.log_fn(f"[night] finished {spec.id} in {_format_duration(rec['elapsed_seconds'])}")
                    self._save_state_and_summary(state)
                    break

                rec["status"] = "failed"
                rec["error"] = res.error or f"exit code {res.exit_code}"
                rec["finished_utc"] = _utc_now()
                self.log_fn(f"[night] FAILED {spec.id} (code={res.exit_code}): {rec['error']}; continuing to next stage")
                self._save_state_and_summary(state)
                break

        return state


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Squishy Studio overnight training ladder")
    parser.add_argument("--ladder", type=str, required=True, help="Path to ladder YAML (e.g. training/configs/night_1.yaml)")
    parser.add_argument("--device", type=str, default=None, help="Optional device override (auto|cuda|mps|cpu)")
    parser.add_argument("--stop-by", type=str, default=None, help="Override local stop-by HH:MM deadline (or 'none')")
    parser.add_argument("--dry-run", action="store_true", help="Validate ladder & all stage configs on CPU and exit")
    parser.add_argument("--reset", action="store_true", help="Ignore prior ladder state.json and start from Stage 1")
    parser.add_argument("--retry-failed", action="store_true", help="Re-run stages previously marked failed")
    args = parser.parse_args(argv)

    repo_root = project_paths.repo_root()
    cache_root = project_paths.cache_dir()
    ladder = LadderConfig.from_yaml(args.ladder)
    if args.stop_by is not None:
        ladder.stop_by_local = None if args.stop_by.strip().lower() == "none" else args.stop_by.strip()

    if args.dry_run:
        total_min = sum(s.time_budget_minutes for s in ladder.stages)
        print(f"[NIGHT DRY-RUN OK] ladder={ladder.name} stages={len(ladder.stages)} "
              f"total_budget={total_min:.0f}m stop_by={ladder.stop_by_local}", flush=True)
        for idx, spec in enumerate(ladder.stages, 1):
            cfg_path = _resolve_repo_path(spec.config, repo_root, cache_root)
            cfg = PlanAConfig.from_yaml(cfg_path)
            print(
                f"  {idx}. {spec.id} ({spec.mode}, {spec.time_budget_minutes:.0f}m) -> "
                f"{cfg.experiment_name} K={cfg.data.unroll_steps} steps={cfg.optim.total_steps} "
                f"wakeup={cfg.model.use_cauchy_wakeup}",
                flush=True,
            )
        return 0

    runner = NightLadderRunner(ladder, repo_root=repo_root, cache_root=cache_root, device=args.device)
    state = runner.run(reset=args.reset, retry_failed=args.retry_failed)
    print(f"[NIGHT DONE] summary={runner.summary_path}", flush=True)
    failed = sum(1 for r in state["stages"].values() if r.get("status") == "failed")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
