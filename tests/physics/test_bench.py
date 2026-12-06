"""The resumable sweep runner (section 3: every long job can resume)."""
import json
import os
import subprocess
import sys

import numpy as np
import pytest

from physics import bench
from physics import scenes as S
from physics.paths import repo_root
from physics.sim import SimSettings


def fake_result(config, valid=True, p99=5.0):
    return {"config": config, "status": "ok", "valid": valid, "gates": {"finite": True, "depth": valid},
            "metrics": {"sim_p99": p99}}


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
    coarse = bench.grid_configs("coarse-gummy")
    assert len(coarse) == 144 == len({bench.config_key(c) for c in coarse})
    assert {c["test"] for c in coarse} == {"T1", "T2", "T3"}
    assert all(c["settings"]["young_modulus"] == 80e3 and c["mesh"] == "boop" for c in coarse)
    for config in coarse:                       # every dt divides the frame
        assert bench.settings_of(config).substeps() in (5, 3, 2)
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
    assert first == {"total": 6, "skipped": 0, "ran": 4, "errors": 0, "crashed": 0, "waiting": 2}
    assert len(lines) == 4 and bench.sweep_status(configs, tmp_path)["waiting"] == 2
    second = bench.run_sweep(configs, tmp_path, runner=runner, log=lines.append)
    assert second == {"total": 6, "skipped": 4, "ran": 2, "errors": 0, "crashed": 0, "waiting": 0}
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
    assert not summary["settings"][key["half"]]["valid"] and not summary["settings"][key["half"]]["complete"]


# ----- GPU: the real measurement on a tiny scene -------------------------------

@pytest.mark.gpu
def test_run_config_measures_everything(tmp_path):
    config = bench.make_config("T1", "placeholder:2", {"iterations": 15},
                               {"height": 0.3, "duration": 1.0}, states=6)
    result = bench.run_config(config, cache=tmp_path / "reference")
    json.dumps(result, default=bench._json_default)                    # JSON ready
    metrics, gates = result["metrics"], result["gates"]
    assert result["status"] == "ok" and result["key"] == bench.config_key(config)
    assert metrics["finite"] and metrics["frames"] == 60 and metrics["vertices"] == 309
    assert metrics["substeps"] == 5 and metrics["v_max"] == pytest.approx(14.6625)
    assert metrics["k_ref"] >= 60 and metrics["k_ref_converged"] and not metrics["reference_cached"]
    assert 0 < metrics["frame_p50_ms"] <= metrics["sim_p99"] <= metrics["frame_max_ms"]
    assert metrics["one_frame"]["states"] == 6 and 0 < metrics["one_frame"]["rms_max"] < 1e-3
    assert metrics["i_self"] == 0 and metrics["inverted_at_end"] == 0
    assert metrics["volume_ratio"] == pytest.approx(1.0, abs=0.05)
    assert 0.0 < metrics["depth"] < 0.03 and 2.0 < metrics["max_speed"] < 3.0
    assert metrics["statistics"]["first_contact_time"] == pytest.approx(0.25, abs=0.035)
    assert "NVIDIA" in result["gpu_before"] or "nvidia-smi failed" in result["gpu_before"]
    assert set(gates) == {"finite", "v_max", "i_self", "depth", "one_frame", "sim_p99", "statistics",
                          "no_inverted_at_rest"}
    assert gates["finite"] and gates["v_max"] and gates["i_self"] and gates["one_frame"]
    assert result["valid"] == all(gates.values())
    # The reference is made once.
    again = bench.run_config(config, cache=tmp_path / "reference")
    assert again["metrics"]["reference_cached"]
    assert again["metrics"]["k_ref"] == metrics["k_ref"]
    assert again["metrics"]["one_frame"]["rms_max"] == pytest.approx(metrics["one_frame"]["rms_max"], abs=2e-4)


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
