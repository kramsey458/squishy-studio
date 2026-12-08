"""Host-only tests of the tools that share the GPU (no GPU needed):
``physics/benchenv.py`` (the flag, the load reading, games, training) and
``physics/keepwarm.py`` (the thread that works between two frames)."""
import subprocess
import time
from types import SimpleNamespace

import pytest

from physics import benchenv
from physics.keepwarm import KeepWarm


# ----- runs/BENCH_ACTIVE ----------------------------------------------------

@pytest.fixture(autouse=True)
def no_timed_job(monkeypatch):
    """The tests do not read the flag of a real benchmark of this machine."""
    monkeypatch.setattr(benchenv, "timed_job_active", lambda path=None: False)
    monkeypatch.setattr(benchenv, "untimed_active", lambda path=None: False)


def test_flag_writes_and_removes_its_own_file(tmp_path):
    path = tmp_path / "BENCH_ACTIVE"
    with benchenv.BenchFlag("test", path=path, period=60.0) as flag:
        assert path.exists() and "test" in path.read_text()
        flag.set(False)
        assert not path.exists()
        flag.set(True)
        assert path.exists()
    assert not path.exists()


def test_flag_that_is_off_leaves_the_file_of_another_job(tmp_path):
    path = tmp_path / "BENCH_ACTIVE"
    path.write_text("another job\n")
    with benchenv.BenchFlag("mine", path=path, period=60.0, active=False):
        assert path.read_text() == "another job\n"
    assert path.read_text() == "another job\n"


def test_flag_can_stay_for_the_job_that_follows(tmp_path):
    path = tmp_path / "BENCH_ACTIVE"
    with benchenv.BenchFlag("first", path=path, period=60.0) as flag:
        flag.leave()
    assert path.exists() and benchenv.flag_is_fresh(path)
    assert not benchenv.flag_is_fresh(path, now=time.time() + benchenv.FLAG_STALE + 1.0)


# ----- games ----------------------------------------------------------------

def _fake_run(lines):
    def run(*args, **kwargs):
        return SimpleNamespace(stdout="\n".join(lines) + "\n")
    return run


@pytest.fixture
def no_owner_flag(monkeypatch):
    monkeypatch.setattr(benchenv, "owner_active", lambda path=None: False)


def test_a_program_in_a_game_folder_is_a_game(monkeypatch, no_owner_flag):
    monkeypatch.setattr(subprocess, "run", _fake_run([
        r"C:\Program Files (x86)\Steam\steam.exe",
        r"C:\Program Files (x86)\Steam\steamapps\common\Some Game\game.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"D:\World of Warcraft\_retail_\Wow.exe",
    ]))
    assert benchenv.game_processes() == ["Wow.exe", "game.exe"]


def test_the_desktop_has_no_game(monkeypatch, no_owner_flag):
    monkeypatch.setattr(subprocess, "run", _fake_run([
        r"C:\Program Files (x86)\Steam\steam.exe",
        r"D:\Apps\Programs\WarcraftRecorder\WarcraftRecorder.exe",
        r"C:\Program Files\Electronic Arts\EA Desktop\EA Desktop\EADesktop.exe",
        r"C:\Windows\explorer.exe",
    ]))
    assert benchenv.game_processes() == []


def test_no_list_of_programs_is_no_game(monkeypatch, no_owner_flag):
    def run(*args, **kwargs):
        raise FileNotFoundError("nvidia-smi")
    monkeypatch.setattr(subprocess, "run", run)
    assert benchenv.game_processes() == []


def test_the_owner_flag_counts_as_a_game(monkeypatch, tmp_path):
    monkeypatch.setattr(subprocess, "run", _fake_run([r"C:\Windows\explorer.exe"]))
    monkeypatch.setattr(benchenv, "runs_dir", lambda: tmp_path)
    assert benchenv.game_processes() == []
    (tmp_path / benchenv.OWNER_FLAG).write_text("the owner tests a page\n", encoding="utf-8")
    assert benchenv.owner_active()
    assert benchenv.game_processes() == [benchenv.OWNER_NAME]
    report = benchenv.load_report(games=benchenv.game_processes(), other_memory_mib=0.0)
    assert not report["clean"]
    assert any("a game uses the GPU" in reason for reason in report["reasons"])


def _quiet_gpu(monkeypatch, *, load=5.0, used=3000.0):
    monkeypatch.setattr(benchenv, "gpu_sample", lambda: {"name": "gpu", "memory_used_mib": used,
                                                          "memory_total_mib": 16000.0, "utilization": load,
                                                          "line": "gpu"})


def test_a_game_makes_a_quiet_reading_not_clean(monkeypatch):
    _quiet_gpu(monkeypatch)
    assert benchenv.load_report(other_memory_mib=3000.0, games=[])["clean"]
    report = benchenv.load_report(other_memory_mib=3000.0, games=["game.exe"])
    assert not report["clean"] and "game.exe" in report["reasons"][0]


def test_memory_of_idle_programs_is_not_load(monkeypatch):
    # A slicer, a chat program and a browser hold 4.2 to 4.7 GB at a few percent of load (M1).
    _quiet_gpu(monkeypatch, load=8.0, used=4700.0)
    assert benchenv.load_report(other_memory_mib=4700.0, games=[])["clean"]
    assert not benchenv.load_report(other_memory_mib=7700.0, games=[])["clean"]      # the game of M0


# ----- waiting, beside a training run ----------------------------------------

def _reports(*rows):
    rows = list(rows)

    def read():
        return dict(rows.pop(0) if len(rows) > 1 else rows[0])
    return read


LOADED = {"clean": False, "reasons": ["GPU load 97% from other programs"], "games": []}
GAME = {"clean": False, "reasons": ["a game uses the GPU (game.exe)"], "games": ["game.exe"]}
QUIET = {"clean": True, "reasons": [], "games": []}


def test_a_timed_job_waits_for_a_loaded_gpu(monkeypatch):
    monkeypatch.setattr(benchenv, "train_active", lambda path=None: True)
    report = benchenv.wait_until_clean(report=_reports(LOADED), timeout=0.0)
    assert not report["clean"]


def test_untimed_work_runs_beside_the_training(monkeypatch):
    monkeypatch.setattr(benchenv, "train_active", lambda path=None: True)
    report = benchenv.wait_until_clean(report=_reports(LOADED), timeout=0.0, share_with_training=True)
    assert report["clean"] and report["shared_with_training"]


def test_untimed_work_yields_to_a_game_also_beside_the_training(monkeypatch):
    monkeypatch.setattr(benchenv, "train_active", lambda path=None: True)
    report = benchenv.wait_until_clean(report=_reports(GAME), timeout=0.0, share_with_training=True)
    assert not report["clean"]


def test_untimed_work_shares_the_gpu_with_load_that_is_not_the_training(monkeypatch):
    # Another session's untimed job writes no flag (2026-12-07): untimed work runs beside it.
    monkeypatch.setattr(benchenv, "train_active", lambda path=None: False)
    report = benchenv.wait_until_clean(report=_reports(LOADED), timeout=0.0, share_with_training=True)
    assert report["clean"] and report["shared_with_other_load"]
    assert not benchenv.wait_until_clean(report=_reports(LOADED), timeout=0.0)["clean"]     # a timed job waits
    report = benchenv.wait_until_clean(report=_reports(GAME), timeout=0.0, share_with_training=True)
    assert not report["clean"]


def test_waiting_ends_after_three_quiet_readings(monkeypatch):
    naps = []
    report = benchenv.wait_until_clean(report=_reports(LOADED, LOADED, QUIET), timeout=600.0, sleep=naps.append)
    assert report["clean"] and len(naps) == 4            # two waits for the load, two between the quiet readings


# ----- the keep-warm thread ---------------------------------------------------

def _wait_for(condition, seconds=2.0):
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.005)
    return False


def test_keepwarm_works_between_frames_and_not_in_them():
    done = []
    warm = KeepWarm(work=lambda: (done.append(time.perf_counter()), time.sleep(0.001)), idle_after=0.5)
    try:
        assert not _wait_for(lambda: done, 0.1)          # no frame yet: no work
        with warm.frame():
            pass
        assert _wait_for(lambda: len(done) > 3)          # the frame ended: the thread works
        with warm.frame():
            time.sleep(0.02)                             # a piece that was in flight ends
            count = len(done)
            time.sleep(0.05)
            assert len(done) == count                    # no work while the frame runs
        assert _wait_for(lambda: len(done) > count)
    finally:
        warm.close()


def test_keepwarm_rests_when_no_frame_comes():
    done = []
    warm = KeepWarm(work=lambda: (done.append(1), time.sleep(0.001)), idle_after=0.05)
    try:
        with warm.frame():
            pass
        assert _wait_for(lambda: done)
        time.sleep(0.2)                                  # longer than idle_after: the thread rests
        count = len(done)
        time.sleep(0.1)
        assert len(done) == count
        with warm.frame():
            assert warm.last_gap > 0.25                  # the caller sees the pause
    finally:
        warm.close()


def test_keepwarm_burst_and_off_switch():
    done = []
    warm = KeepWarm(work=lambda: (done.append(1), time.sleep(0.001)), idle_after=0.5)
    try:
        assert warm.burst(0.02) >= 5 and len(done) >= 5
    finally:
        warm.close()
    off = KeepWarm(work=lambda: done.append("off"), enabled=False)
    with off.frame():
        pass
    time.sleep(0.05)
    assert "off" not in done and off.burst(0.01) == 0
    off.close()


CPU = {"clean": False, "reasons": ["host CPU load 87%"], "games": []}
CPU_AND_GPU = {"clean": False, "reasons": ["GPU load 97% from other programs", "host CPU load 87%"], "games": []}


def test_the_flag_rule_of_a_waiting_timed_job():
    assert not benchenv.flag_wanted(CPU, training=False)           # only the host CPU: the trainer may run
    assert not benchenv.flag_wanted(CPU_AND_GPU, training=True)    # the GPU load is the trainer's
    assert benchenv.flag_wanted(CPU_AND_GPU, training=False)       # GPU load of another program
    assert benchenv.flag_wanted(LOADED, training=True)             # the CPU is quiet: the trainer must yield
    assert benchenv.flag_wanted({**CPU, "games": ["game.exe"]}, training=False)
    assert benchenv.flag_wanted(QUIET, training=False)


def test_a_timed_job_gives_the_gpu_to_the_trainer_while_the_host_cpu_is_loud(tmp_path, monkeypatch):
    path = tmp_path / "BENCH_ACTIVE"
    training = {"on": False}
    monkeypatch.setattr(benchenv, "train_active", lambda path=None: training["on"])
    seen = []
    rows = [CPU, CPU_AND_GPU, LOADED, QUIET, CPU, QUIET, QUIET, QUIET]

    def read():
        index = len(seen)
        training["on"] = index in (1, 2)                           # the trainer runs, then yields to the flag
        seen.append(path.exists())                                 # the flag as the reading before left it
        return dict(rows[index] if index < len(rows) else QUIET)

    with benchenv.BenchFlag("timed", path=path, period=60.0) as flag:
        report = benchenv.wait_until_clean(report=read, timeout=600.0, sleep=lambda seconds: None, flag=flag,
                                           settle=0.0)
        assert report["clean"] and flag.active and path.exists()
    # held at the start, released for the loud CPU, kept away while the trainer runs, taken when the CPU is
    # quiet, held to the clean reading, released when the CPU is loud again, then taken and held to the end
    assert seen[:8] == [True, False, False, True, True, False, True, True]
    assert not path.exists()


def test_a_taken_flag_settles_before_the_wait_ends(tmp_path, monkeypatch):
    monkeypatch.setattr(benchenv, "train_active", lambda path=None: False)
    clock = {"now": 0.0}
    monkeypatch.setattr(benchenv.time, "monotonic", lambda: clock["now"])
    rows = [CPU] + [QUIET] * 40
    count = {"reads": 0}

    def read():
        count["reads"] += 1
        return dict(rows.pop(0))

    def nap(seconds):
        clock["now"] += seconds

    with benchenv.BenchFlag("timed", path=tmp_path / "BENCH_ACTIVE", period=60.0) as flag:
        report = benchenv.wait_until_clean(report=read, timeout=600.0, sleep=nap, flag=flag, settle=20.0)
    assert report["clean"] and report["waited"] >= 40.0            # 20 s of loud CPU, then 20 s with the flag
    assert count["reads"] >= 11


def test_untimed_work_does_not_wait_for_the_host_cpu(monkeypatch):
    monkeypatch.setattr(benchenv, "train_active", lambda path=None: False)
    report = benchenv.wait_until_clean(report=_reports(CPU), timeout=0.0, share_with_training=True)
    assert report["clean"] and report["host_cpu_ignored"]
    report = benchenv.wait_until_clean(report=_reports(CPU_AND_GPU), timeout=0.0, share_with_training=True)
    assert report["clean"] and report["shared_with_other_load"]


def test_untimed_work_yields_to_a_timed_benchmark(monkeypatch):
    monkeypatch.setattr(benchenv, "train_active", lambda path=None: False)
    monkeypatch.setattr(benchenv, "timed_job_active", lambda path=None: True)
    report = benchenv.wait_until_clean(report=_reports(QUIET), timeout=0.0, share_with_training=True)
    assert not report["clean"] and "timed benchmark" in report["reasons"][-1]
    assert benchenv.wait_until_clean(report=_reports(QUIET), timeout=0.0)["clean"]      # a timed job itself


def test_untimed_physics_work_does_not_keep_the_flag_of_a_waiting_timed_job(tmp_path, monkeypatch):
    path = tmp_path / "PHYSICS_ACTIVE"
    with benchenv.UntimedFlag("sweep", path=path, period=60.0):
        assert path.exists() and benchenv.flag_is_fresh(path)
    assert not path.exists()
    monkeypatch.setattr(benchenv, "train_active", lambda path=None: False)
    monkeypatch.setattr(benchenv, "untimed_active", lambda path=None: True)
    with benchenv.BenchFlag("timed", path=tmp_path / "BENCH_ACTIVE", period=60.0) as flag:
        benchenv.wait_until_clean(report=_reports(CPU_AND_GPU, CPU_AND_GPU, QUIET), timeout=600.0,
                                  sleep=lambda seconds: flag.active and pytest.fail("the flag is held"),
                                  flag=flag, settle=0.0, needed=1)
        assert flag.active                                         # taken at the quiet reading
