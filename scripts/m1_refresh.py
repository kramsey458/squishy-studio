#!/usr/bin/env python3
"""The cost of one DAT refresh, by kernel (M1 item B, before attempt 4).

A refresh is one self-contact detection inside the captured graph of the
solver: for the vertex-triangle pairs and for the edge-edge pairs it clears
a hash table, bins the primitives, takes a prefix sum, sorts the keys, packs
the primitives and runs the narrow phase; then it packs the pairs. At the
wall hit of T3 the solver does 3.2 of them in every substep.

    source scripts/env.sh
    python scripts/m1_refresh.py --preset jelly --wait-clean 1800

The state is the first wall hit of the T3 proxy at the chosen setting. Each
stage is captured alone in a CUDA graph and replayed many times with one
wait at the end: the time is the GPU time of the stage as the solver's graph
pays it. The table stages are timed at 64^3 (the release) and at 32^3 with
the same primitives, with no change to a kernel. Results:
``runs/m1/refresh_<preset>.json``. It measures: it changes nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from physics import bench, benchenv, grids  # noqa: E402
from physics import scenes as S  # noqa: E402
from physics.paths import runs_dir  # noqa: E402
from physics.sim import make_sim  # noqa: E402

NOT_CLEAN = 11


BUILDS = ((64, "stable"), (32, "stable"), (64, "scatter"), (32, "scatter"), (16, "scatter"))


def graph_time(function, repeats: int) -> float:
    """Microseconds of GPU time of ``function``, captured alone in a CUDA graph."""
    import torch

    stream = torch.cuda.Stream()
    stream.wait_stream(torch.cuda.current_stream())
    with torch.cuda.stream(stream):
        function()                                        # compile, allocate
    torch.cuda.synchronize()
    graph = torch.cuda.CUDAGraph()
    with torch.cuda.graph(graph, stream=stream):
        function()
    for _ in range(20):
        graph.replay()
    torch.cuda.synchronize()
    begin = time.perf_counter()
    for _ in range(repeats):
        graph.replay()
    torch.cuda.synchronize()
    return (time.perf_counter() - begin) / repeats * 1.0e6


def slot_stages(query, slot, table: int) -> dict:
    """The stages of one hash grid and its query, as functions that share their buffers."""
    import torch
    import triton

    from nedo.collision import hash_kernels as K

    prim, positions, radius = slot.primitives, query.positions, query.radius
    count, width = len(prim), prim.shape[1]
    grid = (triton.cdiv(count, 256),)
    box = {}

    def clear():
        box["counts"] = prim.new_zeros(64 ** 3)
        box["extent"] = prim.new_zeros(1)

    def centers():
        box["keys"] = prim.new_empty(count)
        box["cell"] = positions.new_empty(1)
        box["centers"] = positions.new_empty((3, count))
        K.grid_centers_extent[grid](positions, prim, box["centers"], box["extent"], count, width, 256)

    def histogram():
        K.grid_keys_histogram[grid](*box["centers"].unbind(), box["extent"], box["keys"], box["counts"], box["cell"],
                                    radius, count, not slot.is_vt, 256)

    def prefix():
        box["offsets"] = torch.cat((box["counts"].new_zeros(1), box["counts"].cumsum(0, dtype=torch.int32)))

    def sort():
        box["order"] = torch.argsort(box["keys"], stable=True).int()

    def pack_primitives():
        box["vertices"] = prim.new_empty((width, count))
        box["coordinates"] = positions.new_empty((width * 3, count))
        K.pack_primitives[grid](positions, prim, box["order"], box["vertices"], box["coordinates"], count, width, 256)

    def narrow():
        has_filter = slot.filter_offsets is not None
        K.query_contacts[(len(slot.counts),)](
            positions, box["order"], box["keys"], box["offsets"], box["vertices"], box["coordinates"],
            slot.filters, slot.filter_offsets if has_filter else box["keys"], slot.targets, slot.counts,
            box["cell"], radius, query.epsilon, count, slot.capacity, 64, slot.is_vt, has_filter,
            num_warps=1, enable_fp_fusion=False)

    def summary():
        kept = slot.counts if slot.limit is None else slot.counts.clamp_max(slot.limit)
        offsets = torch.cat((slot.counts.new_zeros(1), kept.cumsum(0)))
        box["summary"] = torch.stack((offsets[-1], slot.counts.max()))

    # The two stages that the size of the table sets, at another size: the same number of primitives in
    # ``table``^3 counters. No kernel reads these buffers.
    def clear_small():
        box["small"] = prim.new_zeros(table ** 3)

    def prefix_small():
        box["small_offsets"] = torch.cat((box["small_counts"].new_zeros(1),
                                          box["small_counts"].cumsum(0, dtype=torch.int32)))

    stages = {"clear": clear, "centers": centers, "histogram": histogram, "prefix": prefix, "sort": sort,
              "pack_primitives": pack_primitives, "narrow": narrow, "summary": summary}

    def fresh():
        """One pass of every stage in order: all buffers are those of one true detection. A stage that is
        replayed alone changes buffers that other stages read (the histogram adds to the counters each
        time), so this runs before each timing."""
        for function in stages.values():
            function()
        keys = box["keys"].long()
        mask = table - 1
        folded = (keys & mask) + table * ((keys >> 6) & mask) + table * table * ((keys >> 12) & mask)
        box["small_counts"] = torch.bincount(folded, minlength=table ** 3).int()

    fresh()
    timed = {**stages, "clear_small": clear_small, "prefix_small": prefix_small}
    return timed, box, fresh


def candidates(box, slot) -> dict:
    """How many primitives the narrow phase reads for one row: the 27 cells around it."""
    keys = box["keys"].cpu().numpy().astype(np.int64)
    counts = np.bincount(keys, minlength=64 ** 3).reshape(64, 64, 64)       # [z, y, x]
    total = np.zeros_like(counts)
    for dz in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                total += np.roll(counts, (dz, dy, dx), axis=(0, 1, 2))
    per_row = total.reshape(-1)[keys]
    return {"cells_used": int((counts > 0).sum()), "per_cell_max": int(counts.max()),
            "candidates_mean": float(per_row.mean()), "candidates_max": int(per_row.max()),
            "cell_m": float(box["cell"][0]), "rows": int(len(slot.counts)), "primitives": int(len(keys)),
            "pairs_kept": int(slot.counts.sum()), "row_max": int(slot.counts.max())}


def measure(args) -> dict:
    import torch
    import triton

    from nedo.collision import hash as H
    from nedo.collision import hash_kernels as K

    mesh = bench.load_mesh(args.mesh)
    settings = grids.chosen_settings(args.preset)
    scene = S.proxy_scene("T3", mesh, settings, analytic=args.analytic, **grids.scenes_for(args.preset)["T3"])
    gate = bench.gate_pass(scene, settings, mesh, checks=False)
    settings = settings.with_(**bench.reserves_from_peaks(gate["buffers"]))
    sim = make_sim(scene, settings)
    substeps = settings.substeps()
    frame = 0
    while frame < 120:                                    # to the first wall hit, and two frames into it
        sim.step(substeps)
        frame += 1
        if min(S.collider_gaps(sim.positions, scene, sim.time).values()) < 0.004:
            break
    sim.step(2 * substeps)
    frame += 2

    # The graph of the solver owns the live state and the query: the surface positions of its last refresh are
    # the input of this measurement.
    live = sim.solver.iteration_graph
    detector = sim.solver.detector
    source = live.query
    query = H.GridQuery(detector, source.positions, source.radius, source.epsilon, source.capacities, capture=False)
    candidate = live.state.candidate.clone()
    result = {"tool": "m1-refresh-2", "preset": args.preset, "analytic": bool(args.analytic), "frame": frame,
              "settings": settings.to_dict(), "gpu_before": bench.gpu_line(), "table": args.table, "slots": {}}

    whole = {}
    for slot in (query.slots if args.stages else ()):
        stages, box, fresh = slot_stages(query, slot, args.table)
        times = {}
        for name, function in stages.items():
            fresh()
            times[name] = graph_time(function, args.repeats)
        fresh()
        result["slots"][slot.kind] = {"stages_us": times, **candidates(box, slot)}
        whole[slot.kind] = sum(times[name] for name in ("clear", "centers", "histogram", "prefix", "sort",
                                                         "pack_primitives", "narrow", "summary"))

    pairs = live.pairs
    packed = [torch.empty_like(tensor) for tensor in (pairs.vertex_ids, pairs.face_ids, pairs.edge_a, pairs.edge_b)]

    def pack_pairs():
        for slot, sources, targets in ((query.vt, packed[0], packed[1]), (query.ee, packed[2], packed[3])):
            K.pack[(triton.cdiv(slot.counts.numel(), 4),)](
                slot.kept, slot.targets, slot.offsets, sources, targets,
                slot.counts.numel(), slot.capacity, 4, 32, not slot.is_vt, num_warps=4)

    def refresh():
        torch.index_select(candidate, 0, detector.surface_ids, out=query.positions)
        query.calculate()

    result["calculate_us"] = graph_time(query.calculate, args.repeats)
    result["select_and_calculate_us"] = graph_time(refresh, args.repeats)
    query.calculate()                                     # the counts and offsets that the pack reads
    result["pack_pairs_us"] = graph_time(pack_pairs, args.repeats)
    result["empty_graph_us"] = graph_time(lambda: query.positions.add_(0.0), args.repeats)
    result["sum_of_stages_us"] = whole
    saved = sum(result["slots"][kind]["stages_us"][big] - result["slots"][kind]["stages_us"][small]
                for kind in whole for big, small in (("clear", "clear_small"), ("prefix", "prefix_small")))
    result["table_saving_us"] = saved
    result["refresh_us"] = result["select_and_calculate_us"] + result["pack_pairs_us"]

    # The grid builds side by side on the same state: the build of the release (64, stable sort) and the
    # others, each as one whole detection (surface choice and both grid queries) in a graph of its own. The
    # builds take turns, so that a drift of the GPU clock does not favour one.
    builds = {}
    kept = (getattr(detector, "grid_log_side", 6), getattr(detector, "grid_scatter", False))
    for side, sort in BUILDS:
        detector.grid_log_side, detector.grid_scatter = side.bit_length() - 1, sort == "scatter"
        other = H.GridQuery(detector, source.positions, source.radius, source.epsilon, source.capacities,
                            capture=False)
        other.positions.copy_(query.positions)
        other.calculate()
        builds[f"{side}-{sort}"] = {"query": other, "us": [], "summary": [int(value) for value in other.summary]}
    detector.grid_log_side, detector.grid_scatter = kept

    def detection(other):
        def run():
            torch.index_select(candidate, 0, detector.surface_ids, out=other.positions)
            other.calculate()
        return run

    for _ in range(args.rounds):
        for build in builds.values():
            build["us"].append(graph_time(detection(build["query"]), args.repeats))
    result["builds"] = {name: {"us": build["us"], "median_us": float(np.median(build["us"])),
                               "min_us": float(min(build["us"])), "summary": build["summary"]}
                        for name, build in builds.items()}
    # The totals must agree. The largest row of the edges need not: a pair of edges is kept in the row of the
    # edge that comes first in the cell order, and the scatter does not fix that order.
    result["builds_agree"] = len({(build["summary"][0], build["summary"][2]) for build in builds.values()}) == 1
    result["gpu_after"] = bench.gpu_line()
    return result


def show(result: dict) -> str:
    lines = [f"{result['preset']}, T3 frame {result['frame']}, one refresh: {result['refresh_us']:.0f} us "
             f"(detection {result['select_and_calculate_us']:.0f}, pair pack {result['pack_pairs_us']:.0f}; "
             f"an empty graph costs {result['empty_graph_us']:.0f})",
             "", "| Stage | VT, us | EE, us |", "|---|---|---|"]
    names = list(result["slots"]["vt"]["stages_us"]) if result["slots"] else []
    for name in names:
        lines.append(f"| {name} | {result['slots']['vt']['stages_us'][name]:.1f} | "
                     f"{result['slots']['ee']['stages_us'][name]:.1f} |")
    for kind, slot in result["slots"].items():
        lines.append(f"{kind}: {slot['primitives']} primitives in {slot['cells_used']} cells of {1000 * slot['cell_m']:.1f} mm, "
                     f"{slot['candidates_mean']:.0f} candidates a row (max {slot['candidates_max']}), "
                     f"{slot['pairs_kept']} pairs kept")
    if names:
        lines.append(f"a table of {result['table']}^3 saves {result['table_saving_us']:.1f} us of a refresh")
    if result.get("builds"):
        lines += ["", "| Grid build (table side, order) | One detection, us (median) | least | Pairs VT, EE |",
                  "|---|---|---|---|"]
        for name, build in result["builds"].items():
            lines.append(f"| {name} | {build['median_us']:.1f} | {build['min_us']:.1f} | "
                         f"{build['summary'][0]}, {build['summary'][2]} |")
        lines.append(f"the builds give the same pair totals: {result['builds_agree']}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mesh", default="boop")
    parser.add_argument("--preset", default="jelly", choices=sorted(bench.PRESETS))
    parser.add_argument("--analytic", action="store_true", help="the solver of the game (analytic room)")
    parser.add_argument("--table", type=int, default=32, help="the smaller table size to compare (a power of 2)")
    parser.add_argument("--repeats", type=int, default=400)
    parser.add_argument("--rounds", type=int, default=5, help="timings of each grid build, in turns")
    parser.add_argument("--no-stages", dest="stages", action="store_false",
                        help="leave out the stages of the build of the release")
    parser.add_argument("--untimed", action="store_true",
                        help="a trial beside other GPU work: no flag, no wait for the host CPU; times do not count")
    parser.add_argument("--wait-clean", type=float, default=0.0)
    parser.add_argument("--leave-flag", action="store_true")
    parser.add_argument("--name")
    args = parser.parse_args(argv)

    benchenv.note_baseline()
    name = args.name or f"refresh_{args.preset}"
    with benchenv.HostLoad() as host, benchenv.BenchFlag(f"m1_refresh {name}", active=not args.untimed) as flag,             benchenv.UntimedFlag(f"m1_refresh {name}", active=args.untimed):
        if args.leave_flag:
            flag.leave()
        time.sleep(5.0)
        report = benchenv.wait_until_clean(host=host, timeout=args.wait_clean, flag=None if args.untimed else flag,
                                           share_with_training=args.untimed,
                                           log=lambda line: print(line, flush=True))
        if not report["clean"]:
            print(f"PAUSED: needs GPU ({'; '.join(report['reasons'])}). Owed: {name}")
            return NOT_CLEAN
        result = measure(args)
        result["untimed"] = bool(args.untimed)
        result["clean_before"] = report
        result["clean_after"] = benchenv.load_report(host=host)
    path = runs_dir() / "m1" / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    print(show(result))
    print(f"wrote {path.relative_to(runs_dir().parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
