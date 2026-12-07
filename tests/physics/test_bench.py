"""The resumable sweep runner (section 3: every long job can resume)."""
import json
import os
import subprocess
import sys

import numpy as np
import pytest

from physics import bench
from physics import reference as R
from physics import scenes as S
from physics.paths import repo_root
from physics.sim import SimSettings


def fake_result(config, valid=True, p99=5.0, states=70, clean=True):
    """A result as ``run_config`` writes it, without the GPU."""
    return {"key": bench.config_key(config), "config": config, "status": "ok", "valid": valid,
            "limits": dict(bench.GATES), "gates": {"finite": True, "depth": valid, "sim_p99": True},
            "test_checks": {}, "timing_clean": clean,
            "metrics": {"sim_p99": p99, "one_frame": {"states": states, "rms_max": 0.001}}}


# ----- configurations ---------------------------------------------------------

def test_config_key_is_stable_and_complete():
    a = bench.make_config("t1", settings={"iterations": 10, "dt": 1 / 180})
    b = bench.make_config("T1", settings={"dt": 1 / 180, "iterations": 10})
    assert bench.config_key(a) == bench.config_key(b)
    assert bench.config_key(a).startswith("T1-dt180-K10-rq5-")
    # A default written out is the same configuration as a default left out.
    assert bench.config_key(bench.make_config("T1")) == bench.config_key(
        bench.make_config("T1", settings={"iterations": SimSettings().iterations}))
    others = [bench.make_config("T2", settings=a["settings"]),
              bench.make_config("T1", settings={**a["settings"], "query_radius": 0.01}),
              bench.make_config("T1", "placeholder:2", a["settings"]),
              bench.make_config("T1", settings=a["settings"], scene={"height": 0.5}),
              bench.make_config("T1", settings={**a["settings"], "young_modulus": 80e3})]
    keys = {bench.config_key(c) for c in others} | {bench.config_key(a)}
    assert len(keys) == len(others) + 1
    # The label is a note, not part of the configuration.
    assert bench.config_key({**a, "label": "x"}) == bench.config_key(a)
    # One setting has one setting key over its tests.
    assert bench.setting_key(a) == bench.setting_key(others[0]) != bench.setting_key(others[1])


def test_grids():
    smoke = bench.grid_configs("smoke")
    assert len(smoke) == 2 and {c["settings"]["iterations"] for c in smoke} == {8, 15}
    from physics import grids

    for name in grids.GRIDS:                    # every named grid of the M0 search
        configs = bench.grid_configs(name)
        assert configs and len(configs) == len({bench.config_key(c) for c in configs}), name
        for config in configs:
            settings = bench.settings_of(config)
            assert settings.substeps() in (5, 3, 2)             # every dt divides the frame
            assert config["mesh"].startswith(("boop", "cache:"))
            assert settings.poisson_ratio == 0.4 and settings.density == 1000.0
            assert settings.dat and settings.predictor_gravity and settings.cuda_graph and settings.reuse_contacts
            if name in ("m1speed", "m1speedtimes"):             # the ladder of M1 item D: from the M0 cap up
                assert config["scene"]["speed"] in grids.M1_SPEEDS and min(grids.M1_SPEEDS) == 8.5
            elif name in ("m1guardspeed", "m1guardspeedtimes", "m1rangespeed"):  # the ladder with the guards, and above
                assert config["scene"]["speed"] in grids.M1_GUARD_SPEEDS
                assert set(grids.M1_SPEEDS) < set(grids.M1_GUARD_SPEEDS)
            elif config["test"] == "T3" and name != "literal":  # the decided launch speed, for every candidate
                assert config["scene"]["speed"] == pytest.approx(8.5)
            if name in ("m1rooms", "m1roomtimes"):
                assert tuple(config["scene"]["room"]) in grids.M1_ROOMS
            if name == "literal":                               # 0.85 x the setting's own formula v_max
                assert config["scene"]["speed"] == pytest.approx(0.85 * settings.v_max) and settings.v_max > 10.0
    assert bench.PRESETS == {"jelly": 25e3, "gummy": 80e3, "rubber": 200e3, "dough": 400e3}
    assert bench.GATES["depth_max"] == 0.005 and bench.GATES["sim_p99_max_ms"] == 10.0


def test_grid_file(tmp_path):
    path = tmp_path / "grid.json"
    path.write_text(json.dumps([{"tests": ["T1"], "axes": {"iterations": [5, 6]}},
                                {"tests": ["T2", "T3"], "base": {"dt": 1 / 120}, "axes": {}}]))
    configs = bench.grid_configs(path)
    assert [c["test"] for c in configs] == ["T1", "T1", "T2", "T3"]
    assert configs[2]["settings"] == {"dt": 1 / 120}


def test_meshes_and_scene_hash():
    assert bench.load_mesh("placeholder:1").num_verts == 55
    ball = bench.load_mesh("ball:1")
    assert ball.verts[:, 1].min() == pytest.approx(0.0)
    with pytest.raises(ValueError):
        bench.load_mesh("teapot")
    config = bench.make_config("T2", "placeholder:1")
    one, two = bench.build_scene(config), bench.build_scene(config)
    assert bench.scene_hash(one) == bench.scene_hash(two)
    moved = bench.build_scene({**config, "scene": {"squash": 0.3}})      # only the plate motion differs
    taller = bench.build_scene(bench.make_config("T1", "placeholder:1", scene={"height": 0.9}))
    assert len({bench.scene_hash(s) for s in (one, moved, taller)}) == 3


def test_surface_contacts_and_recovery():
    mesh = S.placeholder_buddy(1)
    scene = S.throw_scene(mesh, 5.0)
    times = np.arange(8) / 60.0
    frames = np.repeat(scene.positions[None], 8, axis=0)
    reach = 1.2 - frames[0][:, 0].max()
    frames[2:4, :, 0] += reach - 0.001                  # touches the +x wall for two frames
    frames[6, :, 0] += reach + 0.002                    # and again, a little inside
    episodes = bench.surface_contacts(frames, times, scene)
    assert episodes["wall-x+"] == 2 and sum(episodes.values()) == 2

    squash = S.squash_scene(mesh, settle=0.1, lower=0.1, hold=0.1, lift=0.1, recover=0.5)
    times = np.arange(int(round(squash.duration * 60)) + 1) / 60.0
    frames = np.repeat(squash.positions[None], len(times), axis=0).copy()
    low = (times > squash.meta["lower_start"] + 0.01) & (times < squash.meta["lift_end"] + 0.2)
    frames[low, :, 1] *= 0.6                            # squashed until 0.2 s after the lift
    assert bench.squash_recovery(frames, times, squash) == pytest.approx(0.2, abs=1 / 60 + 1e-9)
    frames[times > squash.meta["lower_start"] + 0.01, :, 1] *= 0.5
    assert bench.squash_recovery(frames, times, squash) is None


# ----- the runner, with a fake measurement ------------------------------------

def test_sweep_writes_one_file_each_and_resumes(tmp_path):
    configs = bench.expand_grid({"tests": ["T1", "T2", "T3"], "axes": {"iterations": [5, 10]}})
    calls = []

    def runner(config):
        calls.append(bench.config_key(config))
        return fake_result(config)

    lines = []
    first = bench.run_sweep(configs, tmp_path, runner=runner, limit=4, log=lines.append)
    assert first == {"total": 6, "skipped": 0, "ran": 4, "errors": 0, "crashed": 0, "waiting": 2, "rejected": 0}
    assert len(lines) == 4 and bench.sweep_status(configs, tmp_path)["waiting"] == 2
    second = bench.run_sweep(configs, tmp_path, runner=runner, log=lines.append)
    assert second == {"total": 6, "skipped": 4, "ran": 2, "errors": 0, "crashed": 0, "waiting": 0, "rejected": 0}
    third = bench.run_sweep(configs, tmp_path, runner=runner, log=lines.append)
    assert third["skipped"] == 6 and third["ran"] == 0
    assert sorted(calls) == sorted(bench.config_key(c) for c in configs)      # each ran exactly once

    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == sorted([f"{bench.config_key(c)}.json" for c in configs] + ["manifest.json"])
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["keys"] == [bench.config_key(c) for c in configs]
    stored = json.loads((tmp_path / f"{bench.config_key(configs[0])}.json").read_text())
    assert stored["key"] == bench.config_key(configs[0]) and stored["config"] == configs[0]
    assert b"\r" not in (tmp_path / "manifest.json").read_bytes()


def test_sweep_survives_errors_stops_and_crashes(tmp_path):
    configs = bench.expand_grid({"tests": ["T1"], "axes": {"iterations": [5, 6, 7, 8]}})
    keys = [bench.config_key(c) for c in configs]

    def runner(config):
        k = config["settings"]["iterations"]
        if k == 5:
            raise RuntimeError("solver said no")
        if k == 7:
            raise KeyboardInterrupt
        return fake_result(config)

    with pytest.raises(KeyboardInterrupt):
        bench.run_sweep(configs, tmp_path, runner=runner, log=lambda _: None)
    # An error is a result, the sweep went on, and the stop left no trace.
    assert json.loads((tmp_path / f"{keys[0]}.json").read_text())["status"] == "error"
    assert "solver said no" in json.loads((tmp_path / f"{keys[0]}.json").read_text())["error"]
    assert (tmp_path / f"{keys[1]}.json").exists()
    assert not (tmp_path / f"{keys[2]}.json").exists() and not (tmp_path / f"{keys[2]}.started").exists()
    assert not list(tmp_path.glob("*.tmp"))

    # A configuration that killed its process leaves a marker with a count.
    (tmp_path / f"{keys[2]}.started").write_text("2\n")
    assert bench.sweep_status(configs, tmp_path) == {"total": 4, "done": 2, "interrupted": 1, "waiting": 2}
    ran = []

    def good(config):
        ran.append(bench.config_key(config))
        return fake_result(config)

    # Two deaths are below the limit of three: it gets one more run.
    counts = bench.run_sweep(configs[:3], tmp_path, runner=good, max_attempts=3, log=lambda _: None)
    assert ran == [keys[2]] and counts["ran"] == 1 and not (tmp_path / f"{keys[2]}.started").exists()

    # Three deaths: recorded as crashed, never run again.
    (tmp_path / f"{keys[3]}.started").write_text("3\n")
    counts = bench.run_sweep(configs, tmp_path, runner=good, max_attempts=3, log=lambda _: None)
    assert counts["crashed"] == 1 and ran == [keys[2]]
    crashed = json.loads((tmp_path / f"{keys[3]}.json").read_text())
    assert crashed["status"] == "crashed" and crashed["attempts"] == 3 and not crashed["valid"]
    assert bench.sweep_status(configs, tmp_path)["waiting"] == 0


def test_stop_keeps_the_count_of_real_crashes(tmp_path):
    config = bench.make_config("T1")
    marker = tmp_path / f"{bench.config_key(config)}.started"
    marker.write_text("1\n")

    def stop(_):
        assert marker.read_text().strip() == "2"         # the marker is written before the run
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        bench.run_sweep([config], tmp_path, runner=stop, log=lambda _: None)
    assert marker.read_text().strip() == "1"


def test_duplicates_run_once(tmp_path):
    config = bench.make_config("T1")
    calls = []
    counts = bench.run_sweep([config, dict(config), {**config, "label": "again"}], tmp_path,
                             runner=lambda c: calls.append(1) or fake_result(c), log=lambda _: None)
    assert counts["total"] == 1 and len(calls) == 1


def test_summary_needs_all_three_tests(tmp_path):
    fast = {"iterations": 5}
    slow = {"iterations": 20}
    bad = {"iterations": 2}
    half = {"iterations": 9}
    plan = [(fast, "T1", True, 4.0), (fast, "T2", True, 6.0), (fast, "T3", True, 5.0), (fast, "T0", False, 50.0),
            (slow, "T1", True, 9.0), (slow, "T2", True, 8.0), (slow, "T3", True, 7.0),
            (bad, "T1", True, 2.0), (bad, "T2", False, 2.0), (bad, "T3", True, 2.0),
            (half, "T1", True, 1.0), (half, "T2", True, 1.0)]
    table = {bench.config_key(bench.make_config(t, settings=s)): (v, p) for s, t, v, p in plan}
    configs = [bench.make_config(t, settings=s) for s, t, _, _ in plan]
    bench.run_sweep(configs, tmp_path, runner=lambda c: fake_result(c, *table[bench.config_key(c)]),
                    log=lambda _: None)
    summary = bench.summarise(tmp_path)
    key = {name: bench.setting_key(bench.make_config("T1", settings=s))
           for name, s in (("fast", fast), ("slow", slow), ("bad", bad), ("half", half))}
    assert summary["results"] == 12 and len(summary["settings"]) == 4
    assert summary["ranking"] == [key["fast"], key["slow"]]            # lowest worst-case p99 first
    assert summary["settings"][key["fast"]]["sim_p99"] == 6.0          # T0 is informational
    assert summary["settings"][key["bad"]]["tests"]["T2"]["failed"] == ["depth"]
    assert summary["settings"][key["bad"]]["failed"] == ["T2:depth"]
    assert not summary["settings"][key["half"]]["valid"] and not summary["settings"][key["half"]]["complete"]
    assert summary["settings"][key["fast"]]["states_total"] == 210


def write_results(folder, rows):
    folder.mkdir(parents=True, exist_ok=True)
    for result in rows:
        bench._atomic_json(folder / f"{result['key']}.json", result)


def test_summary_takes_the_worst_test_and_never_pools(tmp_path):
    """sim_p99 of a setting is the worst of T1, T2 and T3 (review M3 and the ruling on it)."""
    a, b = {"iterations": 5}, {"iterations": 6}
    rows = [fake_result(bench.make_config(t, settings=a), True, p) for t, p in (("T1", 3.0), ("T2", 3.0), ("T3", 9.5))]
    rows += [fake_result(bench.make_config(t, settings=b), True, p) for t, p in (("T1", 7.0), ("T2", 7.0), ("T3", 7.0))]
    write_results(tmp_path, rows)
    summary = bench.summarise(tmp_path)
    ka, kb = (bench.setting_key(bench.make_config("T1", settings=x)) for x in (a, b))
    assert summary["settings"][ka]["sim_p99"] == 9.5 and summary["settings"][kb]["sim_p99"] == 7.0
    assert summary["ranking"] == [kb, ka]                  # a pooled percentile would put "a" first


def test_summary_refuses_mixed_results_old_limits_and_few_states(tmp_path):
    """Review S5 and S6."""
    setting = {"iterations": 5}
    rows = [fake_result(bench.make_config(t, settings=setting)) for t in ("T1", "T2", "T3")]
    # 1. Two T3 results of one setting (another launch speed) in one folder: an error, not a silent pick.
    capped = fake_result(bench.make_config("T3", settings=setting, scene={"speed": 2.0}))
    write_results(tmp_path / "mixed", rows + [capped])
    with pytest.raises(ValueError, match="two results for one setting and test"):
        bench.summarise(tmp_path / "mixed")
    # 2. A result made with other limits does not count.
    old = [dict(r) for r in rows]
    old[1] = dict(old[1], limits=dict(bench.GATES, depth_max=0.01))
    write_results(tmp_path / "old", old)
    group = next(iter(bench.summarise(tmp_path / "old")["settings"].values()))
    assert not group["valid"] and "old limits" in group["failed"]
    # 3. Fewer than 200 one-frame states over T1 to T3: not valid.
    few = [fake_result(bench.make_config(t, settings=setting), states=66) for t in ("T1", "T2", "T3")]
    write_results(tmp_path / "few", few)
    group = next(iter(bench.summarise(tmp_path / "few")["settings"].values()))
    assert group["states_total"] == 198 and not group["valid"] and "too few states" in group["failed"]
    # 4. Another number of states is another setting key, so two sweeps cannot be confused.
    assert bench.setting_key(bench.make_config("T1", settings=setting, states=70)) != bench.setting_key(
        bench.make_config("T1", settings=setting, states=30))


def test_summary_takes_frame_times_from_a_second_timing(tmp_path):
    """A timing taken while another program loaded the GPU is replaced by a clean one."""
    setting = {"iterations": 5}
    first = [fake_result(bench.make_config(t, settings=setting), False, 14.0, clean=False) for t in ("T1", "T2", "T3")]
    for row in first:
        row["gates"] = {"finite": True, "depth": True, "sim_p99": False}
    again = [fake_result(bench.make_config(t, settings=setting, mode="timing"), True, 6.0 + i)
             for i, t in enumerate(("T1", "T2", "T3"))]
    write_results(tmp_path / "physics", first)
    write_results(tmp_path / "timing", again)
    key = bench.setting_key(bench.make_config("T1", settings=setting))
    alone = bench.summarise(tmp_path / "physics")["settings"][key]
    assert not alone["valid"] and alone["valid_physics"] and not alone["timing_clean"] and alone["sim_p99"] == 14.0
    merged = bench.summarise(tmp_path / "physics", timing_dir=tmp_path / "timing")
    group = merged["settings"][key]
    assert group["valid"] and group["sim_p99"] == 8.0 and group["timing_clean"] and merged["ranking"] == [key]
    # A physics gate that failed still fails after a second timing.
    first[0]["gates"]["depth"] = False
    write_results(tmp_path / "physics", first)
    assert not bench.summarise(tmp_path / "physics", timing_dir=tmp_path / "timing")["settings"][key]["valid"]


def test_summary_needs_a_reference_and_a_frame_time(tmp_path):
    """``gates`` results have no frame time, ``timing`` results no reference: neither alone is valid."""
    setting = {"iterations": 6}
    gated = []
    for test in ("T1", "T2", "T3"):
        row = fake_result(bench.make_config(test, settings=setting, mode="gates"), True, None)
        row["gates"] = {"finite": True, "depth": True, "one_frame": True}
        del row["metrics"]["sim_p99"]
        gated.append(row)
    timed = [fake_result(bench.make_config(t, settings=setting, mode="timing"), True, 7.0, states=0)
             for t in ("T1", "T2", "T3")]
    write_results(tmp_path / "gates", gated)
    write_results(tmp_path / "timing", timed)
    key = bench.setting_key(bench.make_config("T1", settings=setting))
    alone = bench.summarise(tmp_path / "gates")
    assert not alone["settings"][key]["valid"] and alone["settings"][key]["valid_physics"]
    assert "no frame time" in alone["settings"][key]["failed"] and alone["ranking"] == []
    only_timing = bench.summarise(tmp_path / "timing")["settings"][key]
    assert not only_timing["valid"] and "no reference" in only_timing["failed"]
    merged = bench.summarise(tmp_path / "gates", timing_dir=tmp_path / "timing")
    assert merged["settings"][key]["valid"] and merged["settings"][key]["sim_p99"] == 7.0 and merged["ranking"] == [key]


# ----- GPU: the real measurement on a tiny scene -------------------------------

@pytest.fixture(scope="module")
def measured(tmp_path_factory):
    """One full measurement of a small T1 proxy (a 309-vertex egg, 0.3 m drop)."""
    cache = tmp_path_factory.mktemp("reference")
    config = bench.make_config("T1", "placeholder:2", {"iterations": 15},
                               {"height": 0.3, "duration": 1.0}, states=6)
    return config, cache, bench.run_config(config, cache=cache)


@pytest.mark.gpu
def test_run_config_measures_everything(measured):
    config, cache, result = measured
    json.dumps(result, default=bench._json_default)                    # JSON ready
    metrics, gates = result["metrics"], result["gates"]
    assert result["status"] == "ok" and result["key"] == bench.config_key(config)
    assert result["tool_version"] == bench.TOOL_VERSION and result["limits"] == bench.GATES
    assert metrics["finite"] and metrics["frames"] == 60 and metrics["vertices"] == 309
    assert metrics["substeps"] == 5 and metrics["v_max"] == pytest.approx(14.6625)
    assert metrics["scene_meta"]["tilt_degrees"] == [-90.0, 0.0, 0.0]  # the T1 proxy lies on its back
    assert 0 < metrics["frame_p50_ms"] <= metrics["sim_p99"] <= metrics["frame_max_ms"]
    assert metrics["i_self"] == 0 and metrics["inverted_at_end"] == 0
    assert metrics["volume_ratio"] == pytest.approx(1.0, abs=0.05)
    assert 0.0 < metrics["depth"] < 0.03 and 2.0 < metrics["max_speed"] < 3.0
    assert metrics["statistics"]["first_contact_time"] == pytest.approx(0.25, abs=0.035)
    assert "NVIDIA" in result["gpu_before"] or "nvidia-smi failed" in result["gpu_before"]
    # valid is the four conditions of section 11 plus "no NaN" and "no step-size divergence".
    assert set(gates) == {"finite", "step_scale", "v_max", "i_self", "depth", "k_ref", "one_frame", "statistics",
                          "sim_p99"}
    assert gates["finite"] and gates["v_max"] and gates["i_self"] and gates["one_frame"] and gates["k_ref"]
    assert result["valid"] == all(gates.values())
    # The pass rules of the real test are reported, and do not decide valid.
    assert set(result["test_checks"]) == {"no_inverted_tets", "no_inverted_at_rest", "volume_within_5_percent"}


@pytest.mark.gpu
def test_gates_are_checked_after_every_substep(measured):
    """Review M1."""
    config, cache, result = measured
    metrics = result["metrics"]
    assert metrics["checks_made"] == metrics["frames"] * metrics["substeps"] == 300
    # The deepest moment is at or before the end of its frame, never shallower than a frame-end check.
    assert metrics["depth"] >= metrics["depth_frame_end"] > 0.0
    assert 0 <= metrics["depth_substep"] < 5 and metrics["depth_frame"] >= 1
    assert metrics["i_self"] >= metrics["i_self_frame_end"]


@pytest.mark.gpu
def test_k_ref_is_verified_on_every_state_with_the_impact(measured):
    """Review M2."""
    config, cache, result = measured
    metrics = result["metrics"]
    info = json.loads(next((cache).glob("*/reference.json")).read_text())
    assert info["version"] == R.REFERENCE_VERSION and info["version"] in metrics["reference_key"]
    impacts, sampled = info["impact_frames"], info["sampled_frames"]
    assert impacts and set(impacts) <= set(sampled)                    # the impact is always measured
    episode = info["first_contact_frames"]                             # and the whole first contact episode
    assert len(episode) >= 3 and set(episode) <= set(sampled) and episode == list(range(episode[0], episode[-1] + 1))
    assert metrics["reference_first_contact"] == episode and metrics["reference_sampled"] == sampled
    assert len(sampled) >= 6 and len(sampled) == len(set(sampled))
    assert metrics["one_frame"]["states"] == len(sampled)
    last = info["k_ref_checks"][-1]                                    # 2 * K_ref on every sampled state
    assert last["k"] == info["k_ref"] == metrics["k_ref"] and last["k_doubled"] == 2 * info["k_ref"]
    assert last["states"] == len(sampled) and last["rms_max"] < R.K_REF_TOLERANCE
    assert info["k_ref_verified"] and metrics["k_ref_verified"] and metrics["k_ref_converged"]
    assert 0 < metrics["one_frame"]["rms_max"] < 1e-3
    # The reference is made once.
    again = bench.run_config(config, cache=cache)
    assert again["metrics"]["reference_cached"] and not metrics["reference_cached"]
    assert again["metrics"]["k_ref"] == metrics["k_ref"]
    assert again["metrics"]["one_frame"]["rms_max"] == pytest.approx(metrics["one_frame"]["rms_max"], abs=2e-4)


@pytest.mark.gpu
def test_a_reference_that_is_not_verified_fails_the_gate(tmp_path):
    """Review M2 c: with no room to double, K_ref cannot be verified, and the setting is not valid."""
    scene_options = {"height": 0.3, "duration": 0.5}
    config = bench.make_config("T1", "placeholder:1", {"iterations": 15}, scene_options, states=4)
    settings = bench.settings_of(config)
    scene = bench.build_scene(config, settings)
    reference = bench.get_reference(scene, settings, states=4, cache=tmp_path, k_max=60)
    assert reference["k_ref"] == 60 and not reference["k_ref_verified"] and not reference["k_ref_converged"]
    assert reference["k_ref_checks"] == []                              # no run above k_max


@pytest.mark.gpu
def test_timing_reserves_buffers_and_times_600_frames(measured):
    """Review M3 and the ruling on it."""
    config, cache, result = measured
    metrics = result["metrics"]
    timing = metrics["timing"]
    assert timing["frames"] >= bench.TIMED_FRAMES_MIN == 600 and timing["frames"] == len(timing["frame_ms"])
    # The first frame after each state injection is reported apart and not timed.
    assert timing["runs"] == len(timing["first_frame_ms"]) == 11 and timing["frames"] == 11 * 59
    assert metrics["sim_p99"] == pytest.approx(np.percentile(timing["frame_ms"], 99), abs=1e-3)
    # The gate pass counts the captures of its own run (the first one at least) ...
    assert metrics["growth_events"]["graph_capture"] >= 1
    # ... and with twice the peak reserved, the timed frames have no capture, rebuild or overflow.
    peak, reserve = metrics["buffers_peak"], metrics["reserves"]
    assert reserve["graph_pair_reserve"][0] >= 2 * max(peak["vt_total"], peak["graph_vt_count"])
    assert reserve["grid_row_reserve"] == [2 * peak["vt_max_row"], 2 * peak["ee_max_row"]]
    assert timing["capacities"]["graph_vt_capacity"] >= reserve["graph_pair_reserve"][0]
    assert timing["capacities"]["graph_ee_capacity"] >= reserve["graph_pair_reserve"][1]
    assert metrics["timed_events"] == {"graph_capture": 0, "grid_query_build": 0, "overflow_fallback": 0,
                                       "host_detect": 0}
    assert timing["events_first_frames"]["host_detect"] >= timing["runs"]   # that frame runs on the host
    assert isinstance(result["timing_clean"], bool) and "gpu_utilization" in result["load_before"]
    for row in timing["worst"]:
        assert row["ms"] == pytest.approx(timing["frame_ms"][row["timed_frame"] - 1], abs=1e-3)
        assert 2 <= row["frame"] <= 60 and row["events"] == []


def test_reserves_are_twice_the_peak():
    peaks = {"vt_max_row": 7, "ee_max_row": 12, "vt_total": 900, "graph_vt_count": 1000, "ee_total": 3000,
             "graph_ee_count": 2500}
    assert bench.reserves_from_peaks(peaks) == {"grid_row_reserve": (14, 24), "graph_pair_reserve": (2000, 6000)}
    assert bench.reserves_from_peaks({}) == {"grid_row_reserve": (0, 0), "graph_pair_reserve": (0, 0)}


@pytest.mark.gpu
def test_physics_and_timing_modes(tmp_path):
    scene_options = {"height": 0.2, "duration": 0.5}
    physics = bench.run_config(bench.make_config("T1", "placeholder:1", {"iterations": 8}, scene_options,
                                                 mode="physics"))
    assert physics["status"] == "ok" and "sim_p99" not in physics["gates"] and "one_frame" not in physics["gates"]
    assert {"i_self", "depth", "v_max", "finite", "step_scale"} == set(physics["gates"])
    assert "timing" not in physics["metrics"] and physics["metrics"]["checks_made"] == 150
    timing = bench.run_config(bench.make_config("T1", "placeholder:1", {"iterations": 8}, scene_options,
                                                mode="timing"))
    assert timing["status"] == "ok" and set(timing["gates"]) == {"finite", "step_scale", "v_max", "sim_p99"}
    assert timing["metrics"]["checks_made"] == 0 and timing["metrics"]["timed_frames"] >= 600
    assert bench.config_key(physics["config"]) != bench.config_key(timing["config"])
    gated = bench.run_config(bench.make_config("T1", "placeholder:1", {"iterations": 8}, scene_options,
                                               mode="gates", states=12))
    assert gated["status"] == "ok" and "timing" not in gated["metrics"] and "sim_p99" not in gated["gates"]
    assert {"k_ref", "one_frame", "statistics", "i_self", "depth"} <= set(gated["gates"])
    with pytest.raises(ValueError, match="unknown mode"):
        bench.make_config("T1", mode="fast")


@pytest.mark.gpu
def test_bad_time_step_is_reported_not_run():
    result = bench.run_config(bench.make_config("T1", "placeholder:1", {"dt": 1 / 250}))
    assert result["status"] == "invalid" and not result["valid"] and "does not divide" in result["error"]


@pytest.mark.gpu
@pytest.mark.slow
def test_script_runs_and_resumes(tmp_path):
    script = repo_root() / "scripts" / "bench_sweep.py"
    base = [sys.executable, str(script), "--grid", "smoke", "--out", str(tmp_path / "out")]
    # References of this test go to a folder of its own, not to the real cache.
    run = dict(capture_output=True, text=True, timeout=600, env={**os.environ, "SQUISHY_CACHE": str(tmp_path / "cache")})
    first = subprocess.run(base + ["--limit", "1"], **run)
    assert first.returncode == 10, first.stderr[-2000:]
    assert json.loads(subprocess.run(base + ["--status"], **run).stdout) == {
        "total": 2, "done": 1, "interrupted": 0, "waiting": 1}
    second = subprocess.run(base + ["--supervise"], **run)
    assert second.returncode == 0, second.stderr[-2000:]
    third = subprocess.run(base, **run)
    assert third.returncode == 0 and '"skipped": 2' in third.stdout and '"ran": 0' in third.stdout
    results = [json.loads(p.read_text()) for p in (tmp_path / "out").glob("T0-*.json")]
    assert len(results) == 2 and all(r["status"] == "ok" and r["metrics"]["finite"] for r in results)
    assert "results" in subprocess.run(base + ["--summary"], **run).stdout


def test_a_refused_result_stays_waiting(tmp_path):
    """A timing taken while another program loaded the GPU is kept apart and measured again."""
    configs = [bench.make_config("T1", settings={"iterations": k}) for k in (5, 6, 7)]
    polluted = {bench.config_key(configs[1])}

    def runner(config):
        result = fake_result(config, True, 5.0)
        result["status"] = "ok"
        result["timing_clean"] = bench.config_key(config) not in polluted
        return result

    accept = lambda result: result["timing_clean"]                     # noqa: E731
    first = bench.run_sweep(configs, tmp_path, runner=runner, accept=accept, log=lambda _: None)
    assert first["ran"] == 1 and first["rejected"] == 1 and first["waiting"] == 2     # it stops at the refusal
    assert (tmp_path / f"{bench.config_key(configs[1])}.rejected.json").exists()
    assert bench.sweep_status(configs, tmp_path) == {"total": 3, "done": 1, "interrupted": 0, "waiting": 2}
    polluted.clear()                                                   # the GPU is quiet again
    second = bench.run_sweep(configs, tmp_path, runner=runner, accept=accept, log=lambda _: None)
    assert second["skipped"] == 1 and second["ran"] == 2 and second["rejected"] == 0 and second["waiting"] == 0
    assert bench.summarise(tmp_path)["results"] == 3                   # the refused copy is not a result


def test_linked_settings_follow_an_axis_and_slow_settings_are_dropped():
    spec = {"tests": ["T3"], "mesh": "boop", "base": {"dt": 1 / 120},
            "axes": {"query_radius": [0.005, 0.020], "iterations": [5, 40]},
            "linked": {"query_radius": {"0.02": {"graph_pair_reserve": [1024, 2048]}}},
            "scene": {"T3": {"speed": 8.5}}, "v_max_min": 10.0, "mode": "timing"}
    configs = bench.expand_grid(spec)
    # v_max = (8 + K) * 0.85 * r_q / (2 dt): 5 mm needs K >= 32 at 1/120 s, 20 mm needs K >= 2.
    assert [(c["settings"]["query_radius"], c["settings"]["iterations"]) for c in configs] == [
        (0.005, 40), (0.020, 5), (0.020, 40)]
    assert bench.grid_dropped(spec) == 1
    assert all(bench.settings_of(c).v_max >= 10.0 for c in configs)
    assert "graph_pair_reserve" not in configs[0]["settings"]
    assert bench.settings_of(configs[1]).graph_pair_reserve == (1024, 2048)
    assert all(c["mode"] == "timing" and c["scene"] == {"speed": 8.5} for c in configs)
    # The reserve sizes buffers only: the reference is shared.
    a, b = bench.settings_of(configs[1]), bench.settings_of(configs[1]).with_(graph_pair_reserve=None)
    assert bench.physics_key(a) == bench.physics_key(b) and a.key() != b.key()
    assert bench.physics_key(a) != bench.physics_key(a.with_(query_radius=0.01))


def test_a_late_setting_at_its_default_changes_no_key():
    # A result on disk keeps its key when a setting comes later (SimSettings.keyed).
    from physics.sim import LATE_SETTINGS, SimSettings

    base = SimSettings()
    assert "tet_dat" in LATE_SETTINGS and "tet_dat" not in base.keyed() and "tet_dat" in base.to_dict()
    assert all(name not in base.keyed() for name in LATE_SETTINGS)
    fast = SimSettings(predictor_rounds=48, predictor_progress=True)
    assert fast.keyed()["predictor_rounds"] == 48 and fast.keyed()["predictor_progress"] is True
    assert fast.v_max > base.v_max                                    # more rounds, more travel in a substep
    late = base.with_(tet_dat=True)
    assert late.keyed()["tet_dat"] is True
    assert late.key() != base.key() and bench.physics_key(late) != bench.physics_key(base)
    config = bench.make_config("T1", settings={"iterations": 10})
    assert bench.config_key(config) == bench.config_key(bench.make_config("T1", settings={"iterations": 10,
                                                                                           "tet_dat": False}))
    assert bench.config_key(config) != bench.config_key(bench.make_config("T1", settings={"iterations": 10,
                                                                                           "tet_dat": True}))


def test_near_and_far_pairs():
    """A crossing of surface neighbours is a fold. A crossing of far triangles got past DAT."""
    # A strip of 5 triangles along x, and one triangle far away.
    faces = np.array([[0, 1, 2], [1, 3, 2], [2, 3, 4], [3, 5, 4], [4, 5, 6], [7, 8, 9]])
    edges = np.array([[0, 1], [1, 2], [0, 2], [1, 3], [2, 3], [2, 4], [3, 4], [3, 5], [4, 5], [4, 6], [5, 6],
                      [7, 8], [8, 9], [7, 9]])
    pairs = np.array([[0, 3],        # share no vertex, but vertices 1 and 2 touch vertices 3 and 4 by an edge: near
                      [0, 4],        # vertex 2 and vertex 4 are joined by an edge: near
                      [1, 4],        # also near (3-4, 3-5)
                      [0, 5]])       # another part of the mesh: far
    assert bench.near_far_pairs(pairs, faces, edges, 10) == {"near": 3, "far": 1}
    assert bench.near_far_pairs(pairs[3:], faces, edges, 10) == {"near": 0, "far": 1}
    assert bench.near_far_pairs(np.empty((0, 2)), faces, edges, 10) == {"near": 0, "far": 0}


def test_guards_of_the_game_settings(monkeypatch):
    """The game runs with no guard until the timed gate runs are in. SQUISHY_GUARDS turns them on for a trial."""
    from physics import game_settings as G

    monkeypatch.delenv(G.GUARDS_ENV, raising=False)
    base = G.solver_settings("jelly")
    assert G.GUARDS == "none" and not base.hard_room and not base.tet_dat
    monkeypatch.setenv(G.GUARDS_ENV, "guard")
    guarded = G.solver_settings("jelly")
    assert guarded.hard_room and guarded.tet_dat
    assert guarded.keyed() != base.keyed()                          # a guarded run has its own result key
    only_room = G.solver_settings("jelly", tet_dat=False)             # a change of the caller wins
    assert only_room.hard_room and not only_room.tet_dat
    monkeypatch.setenv(G.GUARDS_ENV, "no such guard")
    with pytest.raises(KeyError):
        G.solver_settings("jelly")
