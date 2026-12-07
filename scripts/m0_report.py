#!/usr/bin/env python3
"""Tables of the M0 search for docs/M0_BENCHMARKS.md, from the result files.

    source scripts/env.sh
    python scripts/m0_report.py search refine contact presets --timing times
    python scripts/m0_report.py burst --frame-times
    python scripts/m0_report.py t0 literal --plain
    python scripts/m0_report.py world spin --gates
    python scripts/m0_report.py confirm1 confirm2 confirm3 --worst
    python scripts/m0_report.py search refine --timing times --into docs/M0_BENCHMARKS.md --marker gummy

Each argument is a folder under ``runs/sweeps/``. With ``--timing`` the frame
times come from that folder (mode ``timing`` results of the same settings).
The output is Markdown: one row for each setting, valid or not with the
reason. Nothing is computed here: every number is read from a result file.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from physics import bench  # noqa: E402
from physics.paths import runs_dir  # noqa: E402

PRESET_OF = {round(value): name for name, value in bench.PRESETS.items()}
TESTS = ("T1", "T2", "T3")


def read(folder: Path) -> list:
    results = []
    for path in sorted(folder.glob("*.json")):
        if path.name == "manifest.json" or path.name.endswith(".rejected.json"):
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        if result.get("config"):
            results.append(result)
    return results


def setting_columns(settings: dict) -> list:
    return [PRESET_OF.get(round(settings["young_modulus"]), f"{settings['young_modulus']:.0f}"),
            f"1/{round(1.0 / settings['dt'])}", str(settings["iterations"]),
            f"{settings['query_radius'] * 1e3:.0f}", f"{settings['body_contact_stiffness']:.0e}",
            f"{settings['self_contact_stiffness']:.0e}", f"{settings['damping_rate']:g}"]


def sort_key(settings: dict) -> tuple:
    return (settings["young_modulus"], settings["dt"], settings["query_radius"], settings["iterations"],
            settings["body_contact_stiffness"], settings["self_contact_stiffness"], settings["damping_rate"])


def mm(value) -> str:
    return "-" if value is None else f"{value * 1e3:.2f}"


def ms(value) -> str:
    return "-" if value is None else f"{value:.2f}"


def search_table(folders: list, timing: Path | None) -> str:
    lines = ["| preset | dt (s) | K | r_q (mm) | k body | k self | damping (1/s) | `v_max` (m/s) "
             "| one-frame T1 / T2 / T3 (mm) | depth T1 / T2 / T3 (mm) | `I_self` | T1 bounce / rest / wobble (%) "
             "| `sim_p99` T1 / T2 / T3 (ms) | quiet GPU | valid | reason |",
             "|" + "---|" * 16]
    rows = []
    for folder in folders:
        summary = bench.summarise(folder, timing_dir=timing)
        raw = {}
        for result in read(folder):
            raw.setdefault(bench.setting_key(result["config"]), {})[result["config"]["test"].upper()] = result
        for key, group in summary["settings"].items():
            tests = group["tests"]
            if not set(tests) & set(TESTS):
                continue
            settings = next(iter(raw[key].values()))["settings"]
            compared = raw[key].get("T1", {}).get("metrics", {}).get("statistics_compared") or {}
            statistics = " / ".join(
                "-" if name not in compared or compared[name].get("relative") is None
                else f"{compared[name]['relative'] * 100:.1f}"
                for name in ("first_bounce_height", "resting_height", "wobble_decay_time"))
            v_max = next((tests[t]["v_max"] for t in TESTS if t in tests), None)
            i_self = [tests[t]["i_self"] for t in TESTS if t in tests and tests[t]["i_self"] is not None]
            timed = [t for t in TESTS if t in tests and tests[t]["sim_p99"] is not None]
            rows.append((sort_key(settings), setting_columns(settings) + [
                "-" if v_max is None else f"{v_max:.1f}",
                " / ".join(mm(tests[t]["one_frame"]) if t in tests else "-" for t in TESTS),
                " / ".join(mm(tests[t]["depth"]) if t in tests else "-" for t in TESTS),
                str(max(i_self)) if i_self else "-",
                statistics,
                " / ".join(ms(tests[t]["sim_p99"]) if t in tests else "-" for t in TESTS),
                "-" if not timed else ("yes" if all(tests[t]["timing_clean"] for t in timed) else "no"),
                "**yes**" if group["valid"] else "no",
                "" if group["valid"] else "; ".join(group["failed"]),
            ]))
    for _, row in sorted(rows, key=lambda item: item[0]):
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def frame_time_table(folders: list) -> str:
    lines = ["| preset | test | K | r_q (mm) | p50 (ms) | p95 (ms) | `sim_p99` (ms) | max (ms) | frames over 16.67 ms "
             "| timed frames | events in timed frames | GPU before (other programs) | host CPU (%) | quiet |",
             "|" + "---|" * 14]
    rows = []
    for folder in folders:
        for result in read(folder):
            metrics, settings = result.get("metrics", {}), result["settings"]
            if metrics.get("sim_p99") is None:
                continue
            load = result.get("load_before", {})
            events = metrics.get("timed_events") or {}
            cpu = result.get("load_after", {}).get("host_cpu_mean")
            rows.append((sort_key(settings) + (result["config"]["test"],), [
                setting_columns(settings)[0], result["config"]["test"].upper(), str(settings["iterations"]),
                f"{settings['query_radius'] * 1e3:.0f}", ms(metrics.get("frame_p50_ms")),
                ms(metrics.get("frame_p95_ms")), ms(metrics["sim_p99"]), ms(metrics.get("frame_max_ms")),
                str(metrics.get("hitches")), str(metrics.get("timed_frames")),
                str(sum(events.get(k, 0) for k in ("graph_capture", "grid_query_build", "overflow_fallback"))),
                f"{load.get('gpu_utilization', float('nan')):.0f}%, {load.get('gpu_other_memory_mib', float('nan')):.0f} MiB",
                "-" if cpu is None else f"{cpu:.0f}", "yes" if result.get("timing_clean") else "no",
            ]))
    for _, row in sorted(rows, key=lambda item: item[0]):
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def plain_table(folders: list) -> str:
    """Physics-mode runs (T0, the literal throw): what happened, no gate."""
    lines = ["| preset | test | K | r_q (mm) | launch (m/s) | `v_max` (m/s) | finite | depth (mm) | `I_self` "
             "| inverted tets | height start / end (m) | volume ratio | bounces | launch held | step scale |",
             "|" + "---|" * 15]
    rows = []
    for folder in folders:
        for result in read(folder):
            metrics, settings = result.get("metrics", {}), result["settings"]
            launch = metrics.get("launch") or {}
            scale = metrics.get("step_scale") or {}
            rows.append((sort_key(settings) + (result["config"]["test"],), [
                setting_columns(settings)[0], result["config"]["test"].upper(), str(settings["iterations"]),
                f"{settings['query_radius'] * 1e3:.0f}", f"{metrics.get('launch_speed', 0.0):.2f}",
                f"{metrics.get('v_max', 0.0):.1f}", str(metrics.get("finite")), mm(metrics.get("depth")),
                str(metrics.get("i_self")), str(metrics.get("inverted_max")),
                f"{metrics.get('height_start', float('nan')):.3f} / {metrics.get('height_end', float('nan')):.3f}",
                f"{metrics.get('volume_ratio', float('nan')):.4f}", str(metrics.get("bounces", "-")),
                str(launch.get("held", "-")), "diverged" if scale.get("diverged") else "ok",
            ]))
    for _, row in sorted(rows, key=lambda item: item[0]):
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def gates_table(folders: list) -> str:
    """One row for each run with each gate by name (the confirmation runs)."""
    lines = ["| run | preset | test | K | r_q (mm) | frame | spin (rad/s) | gates passed | gates failed "
             "| one-frame max (mm) | depth (mm) | `I_self` | inverted tets | launch held | largest speed (m/s) "
             "| finite |",
             "|" + "---|" * 16]
    rows = []
    for folder in folders:
        for result in read(folder):
            metrics, settings, gates = result.get("metrics", {}), result["settings"], result.get("gates", {})
            scene = result["config"].get("scene", {})
            spin = scene.get("spin")
            rows.append(((folder.name,) + sort_key(settings) + (result["config"]["test"],), [
                folder.name, setting_columns(settings)[0], result["config"]["test"].upper(),
                str(settings["iterations"]), f"{settings['query_radius'] * 1e3:.0f}",
                settings.get("frame_velocity", "mean") if settings.get("comoving", True) else "world",
                "-" if not spin else f"{max(abs(v) for v in spin):g}",
                ", ".join(sorted(g for g, ok in gates.items() if ok)) or "-",
                ", ".join(sorted(g for g, ok in gates.items() if not ok)) or "-",
                mm((metrics.get("one_frame") or {}).get("rms_max")), mm(metrics.get("depth")),
                str(metrics.get("i_self")), str(metrics.get("inverted_max")),
                str((metrics.get("launch") or {}).get("held", "-")),
                "-" if metrics.get("max_speed") is None else f"{metrics['max_speed']:.1f}",
                str(metrics.get("finite")),
            ]))
    for _, row in sorted(rows, key=lambda item: item[0]):
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def worst_table(folders: list) -> str:
    """The same settings measured in several folders (review S8): the worst
    run decides, and the spread is shown."""
    lines = ["| preset | K | damping (1/s) | r_q (mm) | test | runs | one-frame max, best to worst run (mm) "
             "| depth, best to worst run (mm) | `I_self`, worst | `sim_p99`, best to worst run (ms) "
             "| failed in any run | passes in every run |",
             "|" + "---|" * 12]
    groups, verdict = {}, {}
    for folder in folders:
        for result in read(folder):
            settings = result["settings"]
            key = sort_key(settings) + (result["config"]["test"].upper(),)
            groups.setdefault(key, {"settings": settings, "runs": []})["runs"].append(result)
    for key in sorted(groups):
        group = groups[key]
        settings, runs = group["settings"], group["runs"]
        one_frame = [(r["metrics"].get("one_frame") or {}).get("rms_max") for r in runs]
        depth = [r["metrics"].get("depth") for r in runs]
        i_self = [r["metrics"].get("i_self") for r in runs if r["metrics"].get("i_self") is not None]
        failed = sorted({g for r in runs for g, ok in r.get("gates", {}).items() if not ok}
                        | {"not ok" for r in runs if r.get("status") != "ok"})

        times = [r["metrics"].get("sim_p99") for r in runs]
        unclean = sum(1 for r in runs if not r.get("timing_clean", True))

        def span(values, scale=1e3):
            values = [v for v in values if v is not None]
            return "-" if not values else f"{min(values) * scale:.2f} to {max(values) * scale:.2f}"

        passes = not failed and all(r.get("valid") for r in runs)
        verdict[key[:-1]] = verdict.get(key[:-1], True) and passes
        lines.append("| " + " | ".join([
            setting_columns(settings)[0], str(settings["iterations"]), f"{settings['damping_rate']:g}",
            f"{settings['query_radius'] * 1e3:.0f}", key[-1], str(len(runs)), span(one_frame), span(depth),
            str(max(i_self)) if i_self else "-",
            span(times, 1.0) + (f" ({unclean} not on a quiet GPU)" if unclean else ""),
            ", ".join(failed) or "-", "**yes**" if passes else "no",
        ]) + " |")
    lines += ["", "| preset | K | damping (1/s) | every test passes in every run |", "|---|---|---|---|"]
    for key in sorted(verdict):
        settings = next(g["settings"] for k, g in groups.items() if k[:-1] == key)
        lines.append(f"| {setting_columns(settings)[0]} | {settings['iterations']} | {settings['damping_rate']:g} "
                     f"| {'**yes**' if verdict[key] else 'no'} |")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folders", nargs="+", help="folders under runs/sweeps/")
    parser.add_argument("--timing", help="folder under runs/sweeps/ with the frame times of the same settings")
    parser.add_argument("--frame-times", action="store_true", help="one row for each timed run")
    parser.add_argument("--plain", action="store_true", help="one row for each run, no gates (T0, literal throw)")
    parser.add_argument("--gates", action="store_true", help="one row for each run with its gates by name")
    parser.add_argument("--worst", action="store_true", help="the same settings in several folders: the worst run")
    parser.add_argument("--into", help="a Markdown file: put the table between the markers of --marker")
    parser.add_argument("--marker", help="name of the marker pair <!-- table:NAME --> ... <!-- /table:NAME -->")
    args = parser.parse_args(argv)
    root = runs_dir() / "sweeps"
    folders = [root / name for name in args.folders]
    if args.frame_times:
        table = frame_time_table(folders)
    elif args.plain:
        table = plain_table(folders)
    elif args.gates:
        table = gates_table(folders)
    elif args.worst:
        table = worst_table(folders)
    else:
        table = search_table(folders, root / args.timing if args.timing else None)
    if args.into:
        put(Path(args.into), args.marker, table)
    else:
        print(table)
    return 0


def put(path: Path, marker: str, table: str) -> None:
    """Replace the block between ``<!-- table:NAME -->`` and ``<!-- /table:NAME -->``."""
    begin, end = f"<!-- table:{marker} -->", f"<!-- /table:{marker} -->"
    text = path.read_text(encoding="utf-8")
    if text.count(begin) != 1 or text.count(end) != 1:
        raise SystemExit(f"{path}: need one {begin} and one {end}")
    head, rest = text.split(begin)
    _, tail = rest.split(end)
    path.write_text(f"{head}{begin}\n{table}\n{end}{tail}", encoding="utf-8", newline="\n")
    print(f"{path}: table {marker}, {len(table.splitlines()) - 2} rows")


if __name__ == "__main__":
    sys.exit(main())
