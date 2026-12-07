"""Tests of scripts/mac_job.py with no network: the ssh call is faked.

They check the command building and quoting, the name rule, the exclude list of a push, the safe extract, the
refusal rules on the Mac side, and the guard command line.
"""
from __future__ import annotations

import importlib.util
import io
import json
import shlex
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_spec = importlib.util.spec_from_file_location("mac_job", REPO_ROOT / "scripts" / "mac_job.py")
mj = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mj)

EVIL = ["python", "-c", "print('a b')", "$(rm -rf ~)", "x; echo pwned", "`id`", "it's", "a\nb", "--", "*"]


class FakeSSH:
    """Stands in for subprocess.run: records each call and answers from a list of (match, rc, stdout, stderr)."""

    def __init__(self, answers=()):
        self.calls = []
        self.answers = list(answers)

    def __call__(self, argv, input=b"", capture_output=True, timeout=None):
        self.calls.append(SimpleNamespace(argv=argv, input=input, words=shlex.split(argv[-1])))
        for i, (match, rc, out, err) in enumerate(self.answers):
            if match(self.calls[-1]):
                if rc is not None:
                    self.answers.pop(i)
                return SimpleNamespace(returncode=rc if rc is not None else 0, stdout=out, stderr=err)
        return SimpleNamespace(returncode=0, stdout=b"{}", stderr=b"")


def sub_is(name):
    return lambda c: "remote" in c.words and c.words[c.words.index("remote") + 3] == name


@pytest.fixture
def fake(monkeypatch):
    f = FakeSSH()
    monkeypatch.setattr(mj, "RUN", f)
    return f


# ---------------------------------------------------------------- names and command building

@pytest.mark.parametrize("name", ["a", "modes-cpu-1", "x" * 40, "0abc9"])
def test_good_names(name):
    assert mj.check_name(name) == name


@pytest.mark.parametrize("name", ["", "-a", "a-", "A", "a_b", "a b", "a;b", "../a", "x" * 41, "a/b", "ä"])
def test_bad_names(name):
    with pytest.raises(ValueError):
        mj.check_name(name)


def test_ssh_argv_quotes_every_argument():
    argv = mj.ssh_argv("mac-a", ["python3", "boop/bin/mac_job.py", *EVIL])
    assert argv[0] == "ssh" and argv[-2] == "mac-a"
    assert "BatchMode=yes" in argv
    assert shlex.split(argv[-1]) == ["python3", "boop/bin/mac_job.py", *EVIL]   # the remote shell gets the exact words


def test_remote_args_carry_the_version():
    a = mj.remote_args("status", "--mac", "m6")
    assert a[:4] == [mj.SYS_PY, mj.REMOTE_SELF, "remote", "--expect"]
    assert a[4] == mj.self_sha() and a[5:] == ["status", "--mac", "m6"]


def test_split_command_keeps_the_command_unparsed():
    head, cmd = mj.split_command(["run", "--name", "a", "--", "python", "--name", "--", "x"])
    assert head == ["run", "--name", "a"] and cmd == ["python", "--name", "--", "x"]
    assert mj.split_command(["status"]) == (["status"], [])


def test_guard_argv_never_waits_and_tags_the_job():
    argv = mj.guard_argv("modes-1", ["python", "x.py"])
    assert argv[:3] == [mj.SYS_PY, mj.GUARD, "run"]
    assert "--wait-s=-1" in argv                         # no want file: no job of the other project yields to us
    assert argv[argv.index("--label") + 1] == "boop: modes-1"
    assert argv[argv.index("--priority") + 1] == "low"
    assert argv[argv.index("--") + 1:] == ["python", "x.py"]
    with pytest.raises(ValueError):
        mj.guard_argv("bad name", ["x"])


def test_job_env_is_clean_and_inside_boop(monkeypatch):
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent")
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    env = mj.job_env("mac1", "a", 2)
    assert "SSH_AUTH_SOCK" not in env and "GITHUB_TOKEN" not in env
    boop = str(mj.boop_home())
    for k in ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "PLAYWRIGHT_BROWSERS_PATH", "npm_config_cache", "TMPDIR",
              "XDG_CACHE_HOME", "TORCH_HOME"):
        assert env[k].startswith(boop), k
    assert env["OMP_NUM_THREADS"] == "2" and env["BOOP_JOB"] == "a"
    assert float(env["PYTORCH_MPS_LOW_WATERMARK_RATIO"]) < float(env["PYTORCH_MPS_HIGH_WATERMARK_RATIO"])


# ---------------------------------------------------------------- the push: exclude list and size limit

def make_tree(root: Path) -> Path:
    d = root / "proj" / "stuff"
    for rel in (".git/config", "node_modules/m/index.js", "runs/r.txt", ".local/secret.txt", "__pycache__/a.pyc",
                "out/frame.png", "venv/bin/python", "ok.txt", "sub/ok2.py", "sub/skip.pyc"):
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    with open(d / "big.bin", "wb") as f:
        f.truncate(21 * 1024 * 1024)
    return d


def test_collect_applies_the_exclude_list(tmp_path):
    d = make_tree(tmp_path)
    files, skipped = mj.collect([d], root=tmp_path / "proj")
    arcs = sorted(a for _, a, _ in files)
    assert arcs == ["stuff/ok.txt", "stuff/sub/ok2.py"]
    assert [a for a, _ in skipped] == ["stuff/big.bin"]


def test_a_named_big_file_goes(tmp_path):
    d = make_tree(tmp_path)
    files, skipped = mj.collect([d / "big.bin"], root=tmp_path / "proj")
    assert [a for _, a, _ in files] == ["stuff/big.bin"] and not skipped


@pytest.mark.parametrize("rel", [".local/secret.txt", ".git/config", "runs/r.txt", "node_modules/m/index.js"])
def test_a_named_excluded_path_is_refused(tmp_path, rel):
    d = make_tree(tmp_path)
    with pytest.raises(ValueError):
        mj.collect([d / rel], root=tmp_path / "proj")


def test_the_job_folder_name_is_refused(tmp_path):
    p = tmp_path / "proj" / ".job" / "x"
    p.parent.mkdir(parents=True)
    p.write_text("x")
    with pytest.raises(ValueError):
        mj.collect([p], root=tmp_path / "proj")


def test_a_file_outside_the_project_goes_by_its_name(tmp_path):
    (tmp_path / "proj").mkdir()
    f = tmp_path / "elsewhere" / "job.py"
    f.parent.mkdir()
    f.write_text("print(1)")
    files, _ = mj.collect([f], root=tmp_path / "proj")
    assert [a for _, a, _ in files] == ["job.py"]


def test_the_push_total_is_capped(tmp_path, monkeypatch):
    d = make_tree(tmp_path)
    monkeypatch.setattr(mj, "MAX_PUSH_MB", 1)
    with pytest.raises(ValueError):
        mj.collect([d / "big.bin"], root=tmp_path / "proj")


# ---------------------------------------------------------------- tar round trip and safe extract

def test_tar_round_trip_has_no_user_names(tmp_path):
    d = make_tree(tmp_path)
    files, _ = mj.collect([d], root=tmp_path / "proj")
    blob = mj.build_tar(files)
    with tarfile.open(fileobj=io.BytesIO(blob)) as tf:
        assert all(m.uname == "" and m.uid == 0 for m in tf.getmembers())
    n = mj.safe_extract(io.BytesIO(blob), tmp_path / "dest", 10 ** 6)
    assert n == 2 and (tmp_path / "dest" / "stuff" / "sub" / "ok2.py").read_text() == "x"


def evil_tar(name, kind=tarfile.REGTYPE):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        info = tarfile.TarInfo(name)
        info.type = kind
        if kind == tarfile.SYMTYPE:
            info.linkname = "/etc/passwd"
            tf.addfile(info)
        else:
            info.size = 1
            tf.addfile(info, io.BytesIO(b"x"))
    buf.seek(0)
    return buf


@pytest.mark.parametrize("name,kind", [("../evil", tarfile.REGTYPE), ("/abs", tarfile.REGTYPE),
                                       ("a/../../b", tarfile.REGTYPE), ("C:/x", tarfile.REGTYPE),
                                       ("a\\b", tarfile.REGTYPE), ("link", tarfile.SYMTYPE),
                                       (".job/exit_code", tarfile.REGTYPE)])
def test_safe_extract_refuses(tmp_path, name, kind):
    with pytest.raises(ValueError):
        mj.safe_extract(evil_tar(name, kind), tmp_path / "d", 10 ** 6)
    assert not (tmp_path / "evil").exists()


def test_safe_extract_size_cap(tmp_path):
    with pytest.raises(ValueError):
        mj.safe_extract(evil_tar("a"), tmp_path / "d", 0)


# ---------------------------------------------------------------- the refusal rules (Mac side)

def guard(**kw):
    g = {"free_pct": 80, "swap_pct": 4.0, "slots": [None, None], "wants": 0, "queue": [], "hold": None, "off": None}
    g.update(kw)
    return g


def test_a_quiet_mac_takes_a_job():
    assert mj.refuse_reasons("m6", guard(), 60.0, 1.0, [], 1.0) == []


@pytest.mark.parametrize("kw,args,word", [
    ({}, dict(running=["other"]), "runs here"),
    ({}, dict(disk=24.9), "free disk"),
    ({}, dict(boop=8.5), "run clean"),
    (dict(slots=[{"label": "x"}, {"label": "y"}]), {}, "no free guard slot"),
    (dict(wants=1), {}, "wait for a slot"),
    (dict(queue=[{"label": "x"}]), {}, "wait for a slot"),
    (dict(hold={"why": "reboot"}), {}, "hold"),
    (dict(off={"why": "depth pro"}), {}, "off"),
    (dict(free_pct=20), {}, "free memory"),
    (dict(swap_pct=30.0), {}, "swap"),
    ({}, dict(load1=9.0), "load"),
])
def test_refusals(kw, args, word):
    a = dict(disk=60.0, boop=1.0, running=[], load1=1.0)
    a.update(args)
    why = mj.refuse_reasons("m6", guard(**kw), a["disk"], a["boop"], a["running"], a["load1"])
    assert why and any(word in w for w in why), why


def test_mac1_is_stricter_than_the_m6():
    assert mj.refuse_reasons("m6", guard(free_pct=35), 60.0, 1.0, [], 6.5) == []
    assert mj.refuse_reasons("mac1", guard(free_pct=35), 60.0, 1.0, [], 6.5)


def test_no_guard_no_job():
    assert any("guard" in w for w in mj.refuse_reasons("m6", None, 60.0, 1.0, [], 1.0))


def test_owns_process_matches_only_our_runner():
    ours = "/usr/bin/python3 /Users/u/boop/bin/mac_job.py remote _runner modes-1"
    assert mj.owns_process(ours, "modes-1")
    assert not mj.owns_process(ours, "modes-2")
    assert not mj.owns_process("/usr/bin/python3 /Users/Shared/x/guard.py run --label modes-1", "modes-1")
    assert not mj.owns_process("", "modes-1")


def test_non_loopback_listeners():
    lines = ["p123", "f5", "n127.0.0.1:8080", "n[::1]:9000", "nlocalhost:1", "n*:5000", "n192.168.1.4:22"]
    assert mj.non_loopback(lines) == ["*:5000", "192.168.1.4:22"]


def test_ps_parse_and_descendants():
    table = mj.parse_ps("  1     0   10     1\n 50     1  100    50\n 60    50  200    60\n 61    60  300    60\n"
                        " 70     1  400    70\nbad line\n")
    assert table[61] == (60, 300, 60)
    assert sorted(mj.descendants(50, table)) == [60, 61]


# ---------------------------------------------------------------- the PC side with a faked ssh

def test_a_bad_name_never_reaches_ssh(fake):
    assert mj.main(["run", "--mac", "m6", "--name", "Bad;Name", "--", "true"]) == mj.EXIT_USAGE
    assert mj.main(["log", "../x"]) == mj.EXIT_USAGE
    assert fake.calls == []


def test_threads_over_the_cap_never_reach_ssh(fake):
    assert mj.main(["run", "--mac", "mac1", "--name", "a", "--threads", "3", "--", "true"]) == mj.EXIT_USAGE
    assert mj.main(["run", "--mac", "mac1", "--name", "a", "--mem-mb", "4000", "--", "true"]) == mj.EXIT_USAGE
    assert fake.calls == []


def test_run_sends_quoted_command_and_the_push(fake, tmp_path, monkeypatch, capsys):
    d = make_tree(tmp_path)
    monkeypatch.setattr(mj, "ROOT", tmp_path / "proj")
    fake.answers = [(sub_is("has"), mj.EXIT_NO_JOB, b"", b""),
                    (sub_is("launch"), 0, json.dumps({"ok": True, "name": "a", "state": "running"}).encode(), b"")]
    rc = mj.main(["run", "--mac", "m6", "--name", "a", "--push", str(d), "--", *EVIL])
    assert rc == 0
    launch = [c for c in fake.calls if "launch" in c.words][0]
    assert launch.argv[-2] == mj.HOSTS["m6"]
    w = launch.words
    assert w[w.index("--") + 1:] == EVIL                 # the exact words, after the shell of the Mac
    assert w[w.index("--threads") + 1] == "6"
    with tarfile.open(fileobj=io.BytesIO(launch.input)) as tf:
        assert sorted(tf.getnames()) == ["stuff/ok.txt", "stuff/sub/ok2.py"]
    has = [c for c in fake.calls if "has" in c.words][0]
    assert has.argv[-2] == mj.HOSTS["mac1"]              # the name must be new on the other Mac too


def test_run_refused_by_the_mac(fake, capsys):
    fake.answers = [(sub_is("has"), mj.EXIT_NO_JOB, b"", b""),
                    (sub_is("launch"), mj.EXIT_REFUSED, json.dumps({"ok": False, "why": ["no free guard slot"]}).encode(),
                     b"")]
    assert mj.main(["run", "--mac", "m6", "--name", "a", "--", "true"]) == mj.EXIT_REFUSED
    assert "no free guard slot" in capsys.readouterr().out


def test_a_name_on_the_other_mac_is_refused(fake):
    fake.answers = [(sub_is("has"), 0, b"", b"")]
    assert mj.main(["run", "--mac", "m6", "--name", "a", "--", "true"]) == mj.EXIT_USAGE
    assert not any("launch" in c.words for c in fake.calls)


def test_a_stale_copy_is_replaced_then_called_again(fake, monkeypatch):
    monkeypatch.setattr(mj, "GUARD", "/x/guard.py")
    fake.answers = [(sub_is("status"), mj.EXIT_STALE, b"", b"STALE"),
                    (lambda c: "cat > boop/bin/.mac_job.py.new" in c.argv[-1], 0, b"", b""),
                    (lambda c: "cat > boop/etc/.mac_lab.json.new" in c.argv[-1], 0, b"", b"")]
    rc, out, err = mj.call("m6", "status", "--mac", "m6")
    assert rc == 0
    kinds = ["push" if "mac_job.py.new" in c.argv[-1] else "private" if "mac_lab.json.new" in c.argv[-1]
             else c.words[5] for c in fake.calls]
    assert kinds == ["status", "push", "private", "status"]
    assert fake.calls[1].input == mj.HERE.read_bytes()
    assert json.loads(fake.calls[2].input) == {"guard": "/x/guard.py"}       # the private path goes beside the copy


def test_auto_takes_the_m6_unless_it_refuses(monkeypatch):
    st = {"m6": {"reachable": True, "refuse": ["a job of ours runs here: x"]}, "mac1": {"reachable": True, "refuse": []}}
    monkeypatch.setattr(mj, "mac_status", lambda m: st[m])
    assert mj.pick_mac("auto")[0] == "mac1"
    st["m6"]["refuse"] = []
    assert mj.pick_mac("auto")[0] == "m6"
    st["m6"]["refuse"] = ["x"]
    st["mac1"] = {"reachable": False}
    mac, why = mj.pick_mac("auto")
    assert mac is None and len(why) == 2
    assert mj.pick_mac("mac1") == ("mac1", [])


def test_fetch_refuses_a_path_outside_the_job(fake):
    assert mj.main(["fetch", "a", "../../etc", "x"]) == mj.EXIT_USAGE
    assert fake.calls == []


def test_clean_with_a_prefix_keeps_the_jobs_of_other_sessions(monkeypatch, tmp_path, capsys):
    """A session deletes only its own finished jobs: another session may not have fetched its results yet."""
    home = tmp_path / "boop"
    for name in ("neon-phone-1", "neon-skin-1"):
        (home / "jobs" / name / mj.META).mkdir(parents=True)
    monkeypatch.setattr(mj, "boop_home", lambda: home)
    monkeypatch.setattr(mj, "jobs_dir", lambda: home / "jobs")
    monkeypatch.setattr(mj, "all_jobs", lambda: [{"name": "neon-phone-1", "state": "finished"},
                                                  {"name": "neon-skin-1", "state": "finished"}])
    monkeypatch.setattr(mj, "dir_gb", lambda p: 0.0)
    a = SimpleNamespace(everything=False, older_than_hours=0.0, cache=False, prefix="neon-phone-")
    assert mj.r_clean(a) == 0
    assert json.loads(capsys.readouterr().out)["removed_jobs"] == ["neon-phone-1"]
    assert not (home / "jobs" / "neon-phone-1").exists() and (home / "jobs" / "neon-skin-1").exists()


def test_clean_passes_the_prefix_and_refuses_a_bad_one(monkeypatch):
    fake = FakeSSH()
    monkeypatch.setattr(mj, "RUN", fake)
    args = mj.build_parser().parse_args(["clean", "--mac", "m6", "--older-than-hours", "0", "--prefix", "neon-phone-"])
    mj.cmd_clean(args)
    words = [c.words for c in fake.calls if "--prefix" in c.words][-1]
    assert words[words.index("--prefix") + 1] == "neon-phone-"
    with pytest.raises(SystemExit):
        mj.build_parser().parse_args(["clean", "--prefix", "x; rm -rf ~"])


def test_clean_with_no_prefix_is_refused_and_calls_nothing(monkeypatch):
    fake = FakeSSH()
    monkeypatch.setattr(mj, "RUN", fake)
    args = mj.build_parser().parse_args(["clean", "--mac", "m6", "--older-than-hours", "0"])
    assert mj.cmd_clean(args) == 2
    assert fake.calls == []

