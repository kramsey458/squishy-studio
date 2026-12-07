#!/usr/bin/env python3
"""mac_job.py: the one door from this project to the two Mac minis of the home lab.

The two Macs serve another project of the owner. That project lets us use them, with hard limits: we work only in
~/boop/ on each Mac, every job of ours runs under that project's guard (one heavy slot, nice 10, paused when memory
is short), and at most one job of ours runs on each Mac at a time. Agents never write raw ssh: they use this file.

    python scripts/mac_job.py status                                  both Macs: load, memory, disk, slots, our jobs
    python scripts/mac_job.py setup --mac m6|mac1                     make or repair ~/boop/ (starts an install job)
    python scripts/mac_job.py run --mac m6|mac1|auto --name NAME [--push PATH ...] -- COMMAND ...
    python scripts/mac_job.py log NAME [--tail N]
    python scripts/mac_job.py wait NAME [--minutes N]                 run it in the background; exit code = the job's
    python scripts/mac_job.py fetch NAME REMOTE_SUBPATH LOCAL_DIR     copy results back
    python scripts/mac_job.py stop NAME                               ours only, by the process group of its runner
    python scripts/mac_job.py clean [--older-than-hours N] [--cache] [--everything]

The Macs: m6 (the M6, 12 cores, prefer it for heavy work) and mac1 (it hosts bots: light jobs only). The SSH aliases
and the path of the job guard on the Macs are private: the file `.local/mac_lab.json` holds them
({"m6": "<alias>", "mac1": "<alias>", "guard": "<path>"}), or BOOP_MAC_M6, BOOP_MAC_MAC1 and BOOP_MAC_GUARD.

A job runs in ~/boop/jobs/NAME/ (the pushed files, the working folder) with its log, its state and its exit code in
~/boop/jobs/NAME/.job/. The command runs with the venv ~/boop/venv (Python 3.13, numpy, scipy, torch with MPS,
aiohttp) on PATH, Node packages in ~/boop/node (Playwright), browsers in ~/boop/pw, and TMPDIR in .job/tmp.

Safety, in the code below:
- Every remote command is a fixed argument list. Each argument is quoted with shlex.quote. Job names match
  [a-z0-9-]. The user command goes to the Mac as quoted arguments and runs with no shell.
- The guard runs with --wait-s -1: the job takes a free slot at once or ends with exit 75. It never writes a want
  file, so no job of the other project gives its slot to us. A job starts only when the guard shows a free slot, no
  waiting job, no hold and enough free memory, disk and swap.
- The runner on the Mac caps the threads, the memory (RSS of the job's processes) and the run time, and stops a job
  that listens on a TCP port that is not loopback.
- No secret goes to the Mac. The job gets a clean environment, not the environment of the ssh session.

This file is also the program on the Mac (python3 ~/boop/bin/mac_job.py remote ...). The Mac side runs on the
system Python 3.9, so this file uses the standard library only and no syntax newer than 3.9.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve()
ROOT = HERE.parent.parent



def _private() -> dict:
    """The SSH aliases and the guard path are private. Here: `.local/mac_lab.json`. On a Mac: `~/boop/etc/mac_lab.json`."""
    for path in (ROOT / ".local" / "mac_lab.json", Path.home() / "boop" / "etc" / "mac_lab.json"):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return {}


_PRIVATE = _private()
HOSTS = {"m6": os.environ.get("BOOP_MAC_M6") or _PRIVATE.get("m6", "boop-mac-m6"),
         "mac1": os.environ.get("BOOP_MAC_MAC1") or _PRIVATE.get("mac1", "boop-mac-1")}
ORDER = ("m6", "mac1")                   # auto and the search for a job name: the M6 first

# Per Mac: the most threads and memory of one job, and the load above which no job of ours starts.
LIMITS = {
    "m6": {"threads": 6, "mem_mb": 5120, "min_free_pct": 30, "max_swap_pct": 25, "max_load1": 8.0,
           "mps_ratio": ("0.3", "0.2")},
    "mac1": {"threads": 2, "mem_mb": 3072, "min_free_pct": 40, "max_swap_pct": 25, "max_load1": 6.0,
             "mps_ratio": ("0.15", "0.1")},
}
MIN_DISK_GB = 25.0                       # no new job when the Mac has less free disk
MAX_BOOP_GB = 8.0                        # no new job when ~/boop/ is larger
MAX_FILE_MB = 20                         # a file in a pushed folder over this size stays home, unless named
MAX_PUSH_MB = 300                        # the most data of one push
MAX_FETCH_MB = 2048
MAX_MINUTES = 720
DEFAULT_MINUTES = 120

GUARD = os.environ.get("BOOP_MAC_GUARD") or _PRIVATE.get("guard", "")   # the job guard on the Macs (read only for us)
SYS_PY = "/usr/bin/python3"
REMOTE_SELF = "boop/bin/mac_job.py"              # relative to the home of the ssh user
GUARD_TEMPFAIL = 75

NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")
EXCLUDE_DIRS = {".git", ".local", "runs", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".venv",
                "venv", ".cache", "out"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo"}
META = ".job"                            # the job's own files, inside the job folder

# Exit codes of this tool.
EXIT_USAGE = 2
EXIT_STALE = 3                           # the copy of this file on the Mac is not this one
EXIT_REFUSED = 5
EXIT_NO_JOB = 6
EXIT_TIMEOUT = 124
EXIT_SSH = 255

# The Python packages of ~/boop/venv, for Python 3.13 on macOS arm64 (resolved 2026-12-06 with
# "uv pip compile --python-platform aarch64-apple-darwin --python-version 3.13" from numpy, scipy, torch, aiohttp).
REQUIREMENTS = """\
aiohappyeyeballs==2.7.1
aiohttp==3.14.5
aiosignal==1.4.0
attrs==26.1.0
filelock==4.3.3
frozenlist==1.8.0
fsspec==2026.9.0
idna==3.21
jinja2==3.1.6
markupsafe==3.0.4
mpmath==1.3.0
multidict==7.2.1
networkx==3.7
numpy==2.5.5
propcache==0.5.4
scipy==1.18.1
setuptools==81.0.0
sympy==1.14.0
torch==2.11.0
typing-extensions==4.16.0
yarl==1.25.1
"""
NODE_PACKAGE = {"name": "boop-mac-lab", "private": True, "dependencies": {"playwright": "1.65.2"}}
PYTHON_VERSION = "3.13"


def self_sha() -> str:
    return hashlib.sha256(HERE.read_bytes()).hexdigest()[:16]


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def split_command(argv: list) -> tuple:
    """The options before the first '--', and the command after it (the command is never parsed)."""
    if "--" in argv:
        i = argv.index("--")
        return argv[:i], argv[i + 1:]
    return argv, []


def check_name(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise ValueError(f"bad job name {name!r}: use 1 to 40 of [a-z0-9-], not starting or ending with '-'")
    return name


# --------------------------------------------------------------------------------------------------------------
# Tar: build (push, fetch) and safe extract (both sides)
# --------------------------------------------------------------------------------------------------------------

def _excluded_dir(part: str) -> bool:
    return part in EXCLUDE_DIRS


def arcbase_for(path: Path, root: Path = ROOT) -> str:
    """The place of a pushed path in the job folder: its path in the project, else its base name."""
    p = path.resolve()
    try:
        rel = p.relative_to(root.resolve())
        arc = rel.as_posix()
    except ValueError:
        arc = p.name
    if arc in ("", "."):
        raise ValueError("push a folder or a file in the project, not the project root")
    parts = PurePosixPath(arc).parts
    if parts[0] == META:
        raise ValueError(f"{arc}: '{META}' is the job's own folder")
    bad = [x for x in parts if _excluded_dir(x)]
    if bad:
        raise ValueError(f"{arc}: '{bad[0]}' is on the exclude list, also when named")
    return arc


def collect(paths, root: Path = ROOT):
    """The files to push: [(local path, arcname, size)], and the skipped files [(arcname, why)].
    A folder is walked with the exclude list and the size limit. A named file goes always (the push total stays)."""
    files, skipped, seen = [], [], set()
    for raw in paths:
        p = Path(raw)
        if not p.is_absolute():
            p = (root / p) if (root / p).exists() else Path.cwd() / p
        if not p.exists():
            raise ValueError(f"{raw}: not found")
        if p.is_symlink():
            raise ValueError(f"{raw}: a symbolic link is not pushed")
        arc = arcbase_for(p, root)
        if p.is_file():
            if arc not in seen:
                seen.add(arc)
                files.append((p, arc, p.stat().st_size))
            continue
        for dirpath, dirnames, filenames in os.walk(p):
            dirnames[:] = sorted(d for d in dirnames
                                 if not _excluded_dir(d) and not os.path.islink(os.path.join(dirpath, d)))
            for fn in sorted(filenames):
                fp = Path(dirpath) / fn
                rel = PurePosixPath(arc) / fp.relative_to(p).as_posix()
                a = rel.as_posix()
                if fp.is_symlink():
                    skipped.append((a, "symbolic link"))
                    continue
                if fp.suffix in EXCLUDE_SUFFIXES:
                    continue
                size = fp.stat().st_size
                if size > MAX_FILE_MB * 1024 * 1024:
                    skipped.append((a, f"{size / 1048576:.1f} MB, over {MAX_FILE_MB} MB (name it to push it)"))
                    continue
                if a not in seen:
                    seen.add(a)
                    files.append((fp, a, size))
    total = sum(s for _, _, s in files)
    if total > MAX_PUSH_MB * 1024 * 1024:
        raise ValueError(f"the push is {total / 1048576:.0f} MB, over {MAX_PUSH_MB} MB")
    return files, skipped


def _clean_info(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


def build_tar(files) -> bytes:
    """A tar (no compression) of [(local path, arcname, size)], with no user names and plain modes."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for path, arc, _ in files:
            info = _clean_info(tarfile.TarInfo(arc))
            st = Path(path).stat()
            info.size, info.mtime, info.mode = st.st_size, int(st.st_mtime), 0o644
            with open(path, "rb") as f:
                tf.addfile(info, f)
    return buf.getvalue()


def safe_member(name: str) -> str:
    """The checked relative path of a tar member, or ValueError."""
    if not name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise ValueError(f"tar member {name!r}: not a plain relative path")
    parts = PurePosixPath(name).parts
    if any(x in ("..", "") for x in parts):
        raise ValueError(f"tar member {name!r}: '..' is not allowed")
    return PurePosixPath(*parts).as_posix()


def safe_extract(stream, dest: Path, max_bytes: int, forbid_meta: bool = True) -> int:
    """Extract regular files and folders only, each inside dest. Give the count of files."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    count, total = 0, 0
    with tarfile.open(fileobj=stream, mode="r|*") as tf:
        for m in tf:
            name = safe_member(m.name)
            if name in (".",):
                continue
            if forbid_meta and PurePosixPath(name).parts[0] == META:
                raise ValueError(f"tar member {name!r}: '{META}' is the job's own folder")
            target = dest / name
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not m.isfile():
                raise ValueError(f"tar member {name!r}: only regular files and folders are allowed")
            total += m.size
            if total > max_bytes:
                raise ValueError(f"the archive is over {max_bytes // 1048576} MB")
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(m)
            with open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            count += 1
    return count


# --------------------------------------------------------------------------------------------------------------
# PC side: ssh
# --------------------------------------------------------------------------------------------------------------

RUN = subprocess.run                     # the tests replace this


def ssh_argv(host: str, remote_args) -> list:
    """ssh with one remote command line, built only from quoted arguments."""
    line = " ".join(shlex.quote(str(a)) for a in remote_args)
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=30", host, line]


def remote_args(sub: str, *args) -> list:
    return [SYS_PY, REMOTE_SELF, "remote", "--expect", self_sha(), sub, *[str(a) for a in args]]


PUSH_SELF = ["sh", "-c", "umask 022 && mkdir -p boop/bin && cat > boop/bin/.mac_job.py.new && "
             "mv boop/bin/.mac_job.py.new boop/bin/mac_job.py"]


PUSH_PRIVATE = ["sh", "-c", "umask 077 && mkdir -p boop/etc && cat > boop/etc/.mac_lab.json.new && "
                "mv boop/etc/.mac_lab.json.new boop/etc/mac_lab.json"]


def push_self(mac: str) -> None:
    if not GUARD:
        raise RuntimeError("no guard path: write .local/mac_lab.json (see the top of this file)")
    r = RUN(ssh_argv(HOSTS[mac], PUSH_SELF), input=HERE.read_bytes(), capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"{mac}: could not copy mac_job.py: {r.stderr.decode(errors='replace').strip()}")
    r = RUN(ssh_argv(HOSTS[mac], PUSH_PRIVATE), input=json.dumps({"guard": GUARD}).encode(), capture_output=True,
            timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"{mac}: could not copy the guard path: {r.stderr.decode(errors='replace').strip()}")


def call(mac: str, sub: str, *args, stdin: bytes = b"", timeout: float = 120.0):
    """Run one remote subcommand. Copy this file to the Mac first when its copy is stale. Give (rc, out, err)."""
    for attempt in range(2):
        try:
            r = RUN(ssh_argv(HOSTS[mac], remote_args(sub, *args)), input=stdin, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return EXIT_SSH, b"", f"{mac}: ssh timed out after {timeout:.0f} s".encode()
        missing = r.returncode in (1, 2, 127) and b"No such file" in r.stderr and b"mac_job.py" in r.stderr
        old = r.returncode == EXIT_USAGE and b"usage: mac_job.py remote" in r.stderr     # an older copy
        if attempt == 0 and (r.returncode == EXIT_STALE or missing or old):
            push_self(mac)
            continue
        return r.returncode, r.stdout, r.stderr
    return r.returncode, r.stdout, r.stderr


def jload(out: bytes):
    try:
        return json.loads(out.decode("utf-8", errors="replace") or "null")
    except ValueError:
        return None


def emit(obj) -> None:
    print(json.dumps(obj, indent=1))


def write_bytes(out: bytes, err: bytes) -> None:
    """Remote text as raw UTF-8: a Windows console code page cannot encode each character of a log."""
    sys.stdout.flush()
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    sys.stderr.buffer.write(err)
    sys.stderr.buffer.flush()


def find_job(name: str, mac: str | None):
    """The Mac that has the job, by asking each Mac in ORDER (only the given one with --mac)."""
    for m in ([mac] if mac else ORDER):
        rc, out, err = call(m, "has", name, timeout=30)
        if rc == 0:
            return m
    return None


# --------------------------------------------------------------------------------------------------------------
# PC side: commands
# --------------------------------------------------------------------------------------------------------------

def mac_status(mac: str) -> dict:
    rc, out, err = call(mac, "status", "--mac", mac, timeout=60)
    st = jload(out) if rc == 0 else None
    if not isinstance(st, dict):
        return {"mac": mac, "host": HOSTS[mac], "reachable": False, "error": err.decode(errors="replace").strip()[-300:]}
    st.update({"mac": mac, "host": HOSTS[mac], "reachable": True})
    return st


def cmd_status(a) -> int:
    rows = [mac_status(m) for m in ORDER]
    if a.json:
        emit(rows)
        return 0
    for s in rows:
        if not s["reachable"]:
            print(f"{s['mac']} ({s['host']}): NOT reachable: {s.get('error')}")
            continue
        g = s.get("guard") or {}
        slots = g.get("slots") or []
        free_slots = sum(1 for x in slots if x is None)
        print(f"{s['mac']} ({s['host']}): load {s['load1']:.2f} of {s['cores']} cores, memory free "
              f"{g.get('free_pct')} %, swap {g.get('swap_pct')} %, disk free {s['disk_free_gb']:.1f} GB, "
              f"~/boop {s['boop_gb']:.2f} GB, guard slots free {free_slots} of {len(slots)}, waiting {g.get('wants')}"
              f"{', HOLD' if g.get('hold') else ''}{', OFF' if g.get('off') else ''}")
        print(f"   venv: {s.get('venv')}   node: {s.get('node')}")
        why = s.get("refuse") or []
        print("   a new job of ours: " + ("can start" if not why else "refused: " + "; ".join(why)))
        for j in s.get("jobs", []):
            print(f"   job {j['name']}: {j['state']}" + (f", exit {j['rc']}" if j.get("rc") is not None else "")
                  + (f", {j['seconds']} s" if j.get("seconds") is not None else "")
                  + (f", {j['reason']}" if j.get("reason") else ""))
    return 0


def pick_mac(want: str) -> tuple:
    """The Mac for a new job: the given one, or with auto the M6 unless it refuses, then Mac 1."""
    if want != "auto":
        return want, []
    reasons = []
    for m in ORDER:
        s = mac_status(m)
        if s["reachable"] and not s.get("refuse"):
            return m, reasons
        reasons.append(f"{m}: " + ("not reachable" if not s["reachable"] else "; ".join(s["refuse"])))
    return None, reasons


def cmd_run(a) -> int:
    check_name(a.name)
    cmd = a.command
    if not cmd:
        raise ValueError("give the command after --")
    files, skipped = collect(a.push or [])
    for arc, why in skipped:
        print(f"not pushed: {arc}: {why}", file=sys.stderr)
    mac, reasons = pick_mac(a.mac)
    if mac is None:
        emit({"ok": False, "why": reasons})
        return EXIT_REFUSED
    lim = LIMITS[mac]
    threads = a.threads or lim["threads"]
    if threads > lim["threads"]:
        raise ValueError(f"{mac}: at most {lim['threads']} threads")
    mem_mb = a.mem_mb or lim["mem_mb"]
    if mem_mb > lim["mem_mb"]:
        raise ValueError(f"{mac}: at most {lim['mem_mb']} MB")
    if not 1 <= a.max_minutes <= MAX_MINUTES:
        raise ValueError(f"--max-minutes: 1 to {MAX_MINUTES}")
    for other in ORDER:                  # one name, one job, on all Macs: log, wait and fetch find it by name
        if other != mac and call(other, "has", a.name, timeout=30)[0] == 0:
            raise ValueError(f"the job {a.name} exists on {other}: pick a new name or clean it there")
    blob = build_tar(files)
    rc, out, err = call(mac, "launch", a.name, "--mac", mac, "--threads", threads, "--mem-mb", mem_mb,
                        "--max-minutes", a.max_minutes, "--", *cmd, stdin=blob, timeout=180)
    res = jload(out)
    if res is None:
        sys.stderr.write(err.decode(errors="replace"))
        return rc or EXIT_SSH
    res.update({"mac": mac, "pushed_files": len(files), "pushed_mb": round(len(blob) / 1048576, 2)})
    emit(res)
    return rc


def _named(a, sub: str, *args, timeout: float = 120.0):
    check_name(a.name)
    mac = find_job(a.name, a.mac)
    if mac is None:
        print(f"no job {a.name} on " + (a.mac or " or ".join(ORDER)), file=sys.stderr)
        return None, EXIT_NO_JOB, b"", b""
    rc, out, err = call(mac, sub, a.name, *args, timeout=timeout)
    return mac, rc, out, err


def cmd_log(a) -> int:
    mac, rc, out, err = _named(a, "log", "--tail", a.tail)
    write_bytes(out, err)
    return rc


def cmd_wait(a) -> int:
    """Wait for the exit-code file. One ssh call waits on the Mac. A dropped connection is tried again."""
    check_name(a.name)
    deadline = time.time() + a.minutes * 60
    mac = find_job(a.name, a.mac)
    if mac is None:
        print(f"no job {a.name}", file=sys.stderr)
        return EXIT_NO_JOB
    while True:
        left = max(1, int(deadline - time.time()))
        rc, out, err = call(mac, "wait", a.name, "--seconds", left, timeout=left + 120)
        if rc == EXIT_SSH and time.time() < deadline:
            time.sleep(30)               # the Mac or the network dropped: try again (this runs in the background)
            continue
        res = jload(out)
        if res is not None:
            res["mac"] = mac
            emit(res)
        else:
            sys.stderr.write(err.decode(errors="replace"))
        if rc == EXIT_TIMEOUT or res is None:
            return rc or EXIT_SSH
        code = res.get("rc")
        return int(code) & 255 if isinstance(code, int) else 1


def cmd_fetch(a) -> int:
    sub = a.subpath.strip("/")
    if sub not in ("", "."):
        safe_member(sub)
    mac, rc, out, err = _named(a, "pack", a.subpath, timeout=1800)
    if rc != 0:
        sys.stderr.write(err.decode(errors="replace"))
        return rc
    n = safe_extract(io.BytesIO(out), Path(a.local_dir), MAX_FETCH_MB * 1048576, forbid_meta=False)
    emit({"ok": True, "mac": mac, "files": n, "into": str(Path(a.local_dir)), "mb": round(len(out) / 1048576, 2)})
    return 0


def cmd_stop(a) -> int:
    mac, rc, out, err = _named(a, "stop", timeout=120)
    write_bytes(out, err)
    return rc


def _prefix(s: str) -> str:
    if s == "":
        return s  # no prefix given: cmd_clean refuses it unless --all-sessions is set
    if not re.fullmatch(r"[a-z0-9-]{1,40}", s):
        raise argparse.ArgumentTypeError("a prefix is 1 to 40 of [a-z0-9-]")
    return s


def cmd_clean(a) -> int:
    if not (a.prefix or a.all_sessions or a.everything):
        # Several sessions share the helper computers. A clean with no prefix deleted results that
        # another session had not fetched yet (2026-12-06), so it is refused.
        emit({"ok": False, "why": "give --prefix <start of your job names> (or --all-sessions if every "
                                  "session's finished jobs may go)"})
        return 2
    code = 0
    for m in ([a.mac] if a.mac else ORDER):
        args = ["--older-than-hours", a.older_than_hours]
        if a.cache:
            args.append("--cache")
        if a.everything:
            args.append("--everything")
        if a.prefix:
            args += ["--prefix", a.prefix]
        rc, out, err = call(m, "clean", *args, timeout=600)
        res = jload(out) or {"ok": False, "error": err.decode(errors="replace").strip()}
        res["mac"] = m
        emit(res)
        code = code or rc
    return code


def cmd_setup(a) -> int:
    push_self(a.mac)
    rc, out, err = call(a.mac, "setup", "--mac", a.mac, timeout=180)
    res = jload(out)
    if res is None:
        sys.stderr.write(err.decode(errors="replace"))
        return rc or EXIT_SSH
    res["mac"] = a.mac
    emit(res)
    if rc == 0 and res.get("name"):
        print(f"next: python scripts/mac_job.py wait {res['name']} --minutes 30   (in the background)", file=sys.stderr)
    return rc


# --------------------------------------------------------------------------------------------------------------
# Mac side
# --------------------------------------------------------------------------------------------------------------

def boop_home() -> Path:
    return Path.home() / "boop"


def jobs_dir() -> Path:
    return boop_home() / "jobs"


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, obj) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def proc_command(pid: int) -> str:
    try:
        r = subprocess.run(["ps", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


def owns_process(cmdline: str, name: str) -> bool:
    """True when the command line is the runner of this job of ours, and nothing else."""
    try:
        words = shlex.split(cmdline)
    except ValueError:
        words = cmdline.split()
    return (len(words) >= 4 and words[-1] == name and words[-2] == "_runner" and words[-3] == "remote"
            and words[-4].endswith(REMOTE_SELF))


def job_state(jd: Path) -> dict:
    job = read_json(jd / META / "job.json", {}) or {}
    res = read_json(jd / META / "result.json", {}) or {}
    name = jd.name
    rc_file = jd / META / "exit_code"
    st = {"name": name, "mac": job.get("mac"), "created": job.get("created"), "cmd": job.get("cmd")}
    if rc_file.exists():
        try:
            rc = int(rc_file.read_text().strip())
        except ValueError:
            rc = None
        st.update({"state": "finished" if rc == 0 else "failed", "rc": rc, "seconds": res.get("seconds"),
                   "reason": res.get("reason"), "peak_mb": res.get("peak_mb"), "ended": res.get("ended")})
        return st
    pid = job.get("runner_pid")
    if pid and owns_process(proc_command(pid), name):
        phase = (read_json(jd / META / "state.json", {}) or {}).get("phase", "starting")
        st.update({"state": "running", "phase": phase, "runner_pid": pid})
    else:
        st.update({"state": "lost", "reason": "no exit code and no runner (a reboot?)"})
    return st


def all_jobs() -> list:
    d = jobs_dir()
    if not d.is_dir():
        return []
    return [job_state(p) for p in sorted(d.iterdir()) if p.is_dir() and NAME_RE.match(p.name)]


def disk_free_gb() -> float:
    st = os.statvfs(str(Path.home()))
    return round(st.f_bavail * st.f_frsize / 1e9, 1)


def dir_gb(path: Path) -> float:
    if not path.exists():
        return 0.0
    r = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True, timeout=300)
    try:
        return round(int(r.stdout.split()[0]) * 1024 / 1e9, 2)
    except (IndexError, ValueError):
        return 0.0


def guard_check() -> dict | None:
    """The guard's own read-only check (JSON), or None."""
    if not os.path.exists(GUARD):
        return None
    try:
        r = subprocess.run([SYS_PY, GUARD, "check"], capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def refuse_reasons(mac: str, guard, disk_gb: float, boop_gb: float, running: list, load1: float) -> list:
    """Why a new job of ours must not start now (empty: it can start)."""
    lim = LIMITS[mac]
    why = []
    if running:
        why.append("a job of ours runs here: " + ", ".join(running))
    if disk_gb < MIN_DISK_GB:
        why.append(f"only {disk_gb} GB free disk (we need {MIN_DISK_GB:.0f} GB)")
    if boop_gb > MAX_BOOP_GB:
        why.append(f"~/boop is {boop_gb} GB (limit {MAX_BOOP_GB:.0f} GB): run clean")
    if not isinstance(guard, dict):
        why.append("no guard check: no job of ours runs without the guard")
        return why
    if guard.get("off"):
        why.append("the guard is off (the Mac is out of the heavy pool)")
    if guard.get("hold"):
        why.append("the guard has a hold")
    slots = guard.get("slots") or []
    if not any(s is None for s in slots):
        why.append("no free guard slot")
    if guard.get("wants") or guard.get("queue"):
        why.append("jobs of the other project wait for a slot")
    free = guard.get("free_pct")
    if free is not None and free < lim["min_free_pct"]:
        why.append(f"only {free} % free memory (we need {lim['min_free_pct']} %)")
    swap = guard.get("swap_pct")
    if swap is not None and swap > lim["max_swap_pct"]:
        why.append(f"swap {swap} % of the RAM (limit {lim['max_swap_pct']} %)")
    if load1 > lim["max_load1"]:
        why.append(f"load {load1:.1f} (limit {lim['max_load1']})")
    return why


def r_status(a) -> int:
    jobs = all_jobs()
    guard = guard_check()
    disk, boop = disk_free_gb(), dir_gb(boop_home())
    load1 = os.getloadavg()[0]
    mac = a.mac
    running = [j["name"] for j in jobs if j["state"] == "running"]
    venv = boop_home() / "venv" / "bin" / "python"
    pw = boop_home() / "node" / "node_modules" / "playwright" / "package.json"
    emit({"cores": os.cpu_count(), "load1": load1, "disk_free_gb": disk, "boop_gb": boop, "guard": guard,
          "jobs": jobs, "refuse": refuse_reasons(mac, guard, disk, boop, running, load1),
          "venv": str(venv.parent.parent) if venv.exists() else "missing",
          "node": ("playwright " + (read_json(pw, {}) or {}).get("version", "?")) if pw.exists() else "missing"})
    return 0


def r_has(a) -> int:
    check_name(a.name)
    return 0 if (jobs_dir() / a.name).is_dir() else EXIT_NO_JOB


def job_env(mac: str, name: str, threads: int) -> dict:
    """A clean environment: nothing of the ssh session, caches and temp files inside ~/boop."""
    b = boop_home()
    jd = jobs_dir() / name
    t = str(int(threads))
    env = {
        "HOME": str(Path.home()), "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("LOGNAME", ""),
        "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8",
        "PATH": f"{b}/venv/bin:{b}/node/node_modules/.bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "VIRTUAL_ENV": f"{b}/venv", "NODE_PATH": f"{b}/node/node_modules",
        "UV_CACHE_DIR": f"{b}/cache/uv", "UV_PYTHON_INSTALL_DIR": f"{b}/python", "UV_NO_PROGRESS": "1",
        "PLAYWRIGHT_BROWSERS_PATH": f"{b}/pw", "npm_config_cache": f"{b}/cache/npm",
        "npm_config_update_notifier": "false", "PIP_CACHE_DIR": f"{b}/cache/pip", "XDG_CACHE_HOME": f"{b}/cache/xdg",
        "XDG_CONFIG_HOME": f"{b}/cache/config", "XDG_DATA_HOME": f"{b}/cache/data",
        "TORCH_HOME": f"{b}/cache/torch", "MPLCONFIGDIR": f"{b}/cache/mpl", "TMPDIR": f"{jd}/{META}/tmp/",
        "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "OMP_NUM_THREADS": t, "VECLIB_MAXIMUM_THREADS": t, "OPENBLAS_NUM_THREADS": t, "MKL_NUM_THREADS": t,
        "NUMEXPR_MAX_THREADS": t, "BOOP_THREADS": t,
        # The MPS allocator cap, as a part of the GPU's recommended working set. The low mark must stay under it.
        "PYTORCH_MPS_HIGH_WATERMARK_RATIO": LIMITS[mac]["mps_ratio"][0],
        "PYTORCH_MPS_LOW_WATERMARK_RATIO": LIMITS[mac]["mps_ratio"][1],
        "BOOP_JOB": name, "BOOP_MAC": mac, "BOOP_HOME": str(b),
    }
    return env


class _Lock:
    """An exclusive lock of ~/boop/.launch.lock, so two launches cannot both pass the one-job check."""

    def __enter__(self):
        import fcntl
        boop_home().mkdir(parents=True, exist_ok=True)
        self.f = open(boop_home() / ".launch.lock", "a+")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.f.close()


def launch(name: str, mac: str, cmd: list, threads: int, mem_mb: int, max_minutes: int, stream) -> tuple:
    """Check, unpack and start one job. Give (exit code, result)."""
    check_name(name)
    lim = LIMITS[mac]
    if not (1 <= threads <= lim["threads"] and 256 <= mem_mb <= lim["mem_mb"] and 1 <= max_minutes <= MAX_MINUTES):
        return EXIT_REFUSED, {"ok": False, "why": [f"limits of {mac}: threads <= {lim['threads']}, "
                                                   f"mem_mb <= {lim['mem_mb']}, minutes <= {MAX_MINUTES}"]}
    with _Lock():
        jd = jobs_dir() / name
        if jd.exists():
            return EXIT_REFUSED, {"ok": False, "why": [f"the job {name} exists: pick a new name or clean it"]}
        running = [j["name"] for j in all_jobs() if j["state"] == "running"]
        why = refuse_reasons(mac, guard_check(), disk_free_gb(), dir_gb(boop_home()), running, os.getloadavg()[0])
        if why:
            return EXIT_REFUSED, {"ok": False, "why": why}
        (jd / META / "tmp").mkdir(parents=True)
        try:
            n = safe_extract(stream, jd, MAX_PUSH_MB * 1048576)
        except (ValueError, tarfile.TarError) as e:
            shutil.rmtree(jd, ignore_errors=True)
            return EXIT_REFUSED, {"ok": False, "why": [f"bad push: {e}"]}
        job = {"name": name, "mac": mac, "cmd": cmd, "threads": threads, "mem_mb": mem_mb,
               "max_minutes": max_minutes, "created": now_iso(), "label": f"boop: {name}", "files": n}
        write_json(jd / META / "job.json", job)
        p = subprocess.Popen([SYS_PY, str(Path.home() / REMOTE_SELF), "remote", "_runner", name],
                             cwd=str(jd), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        job["runner_pid"] = p.pid       # also the process group: the runner leads its own session
        write_json(jd / META / "job.json", job)
    # Report what the guard did in the first seconds: started, or refused (exit 75).
    end = time.time() + 15
    while time.time() < end:
        st = job_state(jd)
        if st["state"] != "running" or st.get("phase") == "running":
            break
        time.sleep(0.5)
    st = job_state(jd)
    ok = st["state"] == "running" or st.get("rc") == 0
    res = {"ok": ok, "name": name, "state": st["state"], "phase": st.get("phase"), "rc": st.get("rc"),
           "files": n, "log_tail": tail_text(jd / META / "log.txt", 8) if not ok else None}
    return (0 if ok else EXIT_REFUSED), res


def r_launch(a) -> int:
    cmd = a.command
    if not cmd:
        emit({"ok": False, "why": ["no command"]})
        return EXIT_USAGE
    rc, res = launch(a.name, a.mac, cmd, a.threads, a.mem_mb, a.max_minutes, sys.stdin.buffer)
    emit(res)
    return rc


def tail_text(path: Path, n: int) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 256 * 1024))
            data = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = data.splitlines()
    return "\n".join(lines[-n:]) + ("\n" if lines else "")


def r_log(a) -> int:
    check_name(a.name)
    jd = jobs_dir() / a.name
    if not jd.is_dir():
        return EXIT_NO_JOB
    sys.stdout.write(tail_text(jd / META / "log.txt", max(1, min(a.tail, 5000))))
    st = job_state(jd)
    sys.stderr.write(f"[{a.name}: {st['state']}" + (f", exit {st['rc']}" if st.get("rc") is not None else "") + "]\n")
    return 0


def r_wait(a) -> int:
    check_name(a.name)
    jd = jobs_dir() / a.name
    if not jd.is_dir():
        return EXIT_NO_JOB
    end = time.time() + max(1, a.seconds)
    while True:
        st = job_state(jd)
        if st["state"] != "running":
            st["log_tail"] = tail_text(jd / META / "log.txt", 15)
            emit(st)
            return 0
        if time.time() > end:
            emit(st)
            return EXIT_TIMEOUT
        time.sleep(5)


def r_pack(a) -> int:
    check_name(a.name)
    jd = (jobs_dir() / a.name).resolve()
    if not jd.is_dir():
        return EXIT_NO_JOB
    sub = a.subpath.strip("/")
    target = jd if sub in ("", ".") else (jd / safe_member(sub)).resolve()
    if target != jd and jd not in target.parents:
        sys.stderr.write("the path is outside the job\n")
        return EXIT_USAGE
    if not target.exists():
        sys.stderr.write(f"{sub}: not found in the job\n")
        return EXIT_USAGE
    # The archive holds the folder's contents (or the one file), so they land directly in the local folder.
    base = target.parent if target.is_file() else target
    items = [target] if target.is_file() else sorted(p for p in target.rglob("*") if p.is_file() and not p.is_symlink())
    buf = io.BytesIO()
    total = 0
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for p in items:
            if p.relative_to(jd).parts[:2] == (META, "tmp"):
                continue
            total += p.stat().st_size
            if total > MAX_FETCH_MB * 1048576:
                sys.stderr.write(f"over {MAX_FETCH_MB} MB: fetch a smaller part\n")
                return EXIT_REFUSED
            info = _clean_info(tarfile.TarInfo(p.relative_to(base).as_posix()))
            info.size, info.mtime, info.mode = p.stat().st_size, int(p.stat().st_mtime), 0o644
            with open(p, "rb") as f:
                tf.addfile(info, f)
    sys.stdout.buffer.write(buf.getvalue())
    return 0


def r_stop(a) -> int:
    check_name(a.name)
    jd = jobs_dir() / a.name
    if not jd.is_dir():
        return EXIT_NO_JOB
    job = read_json(jd / META / "job.json", {}) or {}
    pid = job.get("runner_pid")
    st = job_state(jd)
    if st["state"] != "running" or not pid:
        emit({"ok": True, "name": a.name, "state": st["state"], "note": "not running: nothing to stop"})
        return 0
    if not owns_process(proc_command(pid), a.name):
        emit({"ok": False, "name": a.name, "why": "the recorded process is not our runner: nothing stopped"})
        return EXIT_REFUSED
    write_json(jd / META / "stop.json", {"at": now_iso()})
    os.killpg(int(pid), signal.SIGTERM)  # the runner and the guard: the guard stops the job's group, then ends
    end = time.time() + 90
    while time.time() < end and job_state(jd)["state"] == "running":
        time.sleep(1)
    st = job_state(jd)
    emit({"ok": st["state"] != "running", "name": a.name, "state": st["state"], "rc": st.get("rc")})
    return 0 if st["state"] != "running" else 1


def ps_table() -> dict:
    """pid: (ppid, rss_kb, pgid) of each process."""
    r = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,rss=,pgid="], capture_output=True, text=True, timeout=30)
    return parse_ps(r.stdout)


def parse_ps(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        f = line.split()
        if len(f) == 4 and all(x.isdigit() for x in f):
            out[int(f[0])] = (int(f[1]), int(f[2]), int(f[3]))
    return out


def descendants(root: int, table: dict) -> list:
    kids = {}
    for pid, row in table.items():
        ppid = row[0]
        kids.setdefault(ppid, []).append(pid)
    out, todo = [], list(kids.get(root, []))
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(kids.get(p, []))
    return out


def non_loopback(lsof_lines) -> list:
    """The listening addresses (lsof -F n lines) that are not loopback."""
    bad = []
    for line in lsof_lines:
        if not line.startswith("n"):
            continue
        addr = line[1:]
        host = addr.rsplit(":", 1)[0]
        if host.startswith("127.") or host in ("[::1]", "localhost"):
            continue
        bad.append(addr)
    return bad


def listeners(pids: list) -> list:
    if not pids:
        return []
    try:
        r = subprocess.run(["lsof", "-nP", "-a", "-iTCP", "-sTCP:LISTEN", "-p", ",".join(map(str, pids)), "-Fn"],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    return non_loopback(r.stdout.splitlines())


def guard_argv(name: str, cmd: list) -> list:
    """The guard command of one job. --wait-s=-1: take a free slot at once or end with 75. So the guard never writes
    a want file, and no job of the other project gives its slot to us. --priority low: a job of theirs that waits
    goes first. The label tags the job as ours in the guard's log."""
    return [SYS_PY, GUARD, "run", "--label", f"boop: {check_name(name)}", "--priority", "low", "--wait-s=-1", "--",
            *cmd]


def r_runner(a) -> int:
    """The detached runner of one job: the guard, the caps, the exit-code file."""
    name = check_name(a.name)
    jd = jobs_dir() / name
    meta = jd / META
    job = read_json(meta / "job.json", {})
    stop = {"asked": False}

    def on_signal(signum, frame):
        stop["asked"] = True

    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, on_signal)
    argv = guard_argv(name, job["cmd"])
    log = open(meta / "log.txt", "ab")
    log.write(f"mac_job: {now_iso()} start {name} on {job['mac']}: {json.dumps(job['cmd'])}\n".encode())
    log.flush()
    t0 = time.time()
    try:
        g = subprocess.Popen(argv, cwd=str(jd), env=job_env(job["mac"], name, job["threads"]), stdin=subprocess.DEVNULL,
                             stdout=log, stderr=subprocess.STDOUT)
    except OSError as e:
        log.write(f"mac_job: the guard did not start: {e}\n".encode())
        log.close()
        write_json(meta / "result.json", {"rc": GUARD_TEMPFAIL, "reason": f"guard did not start: {e}",
                                          "ended": now_iso(), "seconds": 0, "peak_mb": 0})
        (meta / "exit_code").write_text(str(GUARD_TEMPFAIL))
        return 0
    reason, peak, started, job_pgid, killed_at, last_net = None, 0, None, None, None, 0.0
    write_json(meta / "state.json", {"phase": "guard"})
    while g.poll() is None:
        table = ps_table()
        kids = descendants(g.pid, table)
        if kids and started is None:
            started = time.time()
            direct = [p for p in kids if table[p][0] == g.pid]
            job_pgid = table[direct[0]][2] if direct else None    # the guard starts the job in a session of its own
            write_json(meta / "state.json", {"phase": "running", "since": now_iso(), "pgid": job_pgid})
        rss_mb = sum(table[p][1] for p in kids if p in table) // 1024
        peak = max(peak, rss_mb)
        if reason is None:
            if stop["asked"]:
                reason = "stopped by mac_job stop"         # the guard got the same SIGTERM: send no second one
            elif rss_mb > job["mem_mb"]:
                reason = f"memory cap: {rss_mb} MB over {job['mem_mb']} MB"
            elif time.time() - t0 > job["max_minutes"] * 60:
                reason = f"time cap: over {job['max_minutes']} minutes"
            elif kids and time.time() - last_net > 15:
                last_net = time.time()
                bad = listeners(kids)
                if bad:
                    reason = "listens on a port that is not loopback: " + ", ".join(bad)
            if reason:
                log.write(f"mac_job: {now_iso()} {reason}: the job stops\n".encode())
                log.flush()
                killed_at = time.time()
                if not stop["asked"]:
                    try:
                        g.send_signal(signal.SIGTERM)     # the guard stops the job's group (TERM, KILL after 30 s)
                    except OSError:
                        pass
        if killed_at and time.time() - killed_at > 60 and g.poll() is None:
            try:
                g.kill()
            except OSError:
                pass
        time.sleep(1 if reason else 2)     # 2 s: a fast job can pass the memory cap by GBs in 5 s
    # The guard has ended. A process of the job's group that still lives is ours: end it.
    if job_pgid:
        end = time.time() + 30
        while time.time() < end and any(row[2] == job_pgid for row in ps_table().values()):
            time.sleep(1)
        if any(row[2] == job_pgid for row in ps_table().values()):
            try:
                os.killpg(job_pgid, signal.SIGKILL)
            except OSError:
                pass
    rc = g.returncode
    seconds = round(time.time() - (started or t0))
    log.write(f"mac_job: {now_iso()} end {name}: exit {rc}, {seconds} s, peak {peak} MB"
              f"{', ' + reason if reason else ''}\n".encode())
    log.close()
    write_json(meta / "result.json", {"rc": rc, "reason": reason, "ended": now_iso(), "seconds": seconds,
                                      "peak_mb": peak, "guard_started_job": started is not None})
    tmp = meta / "exit_code.tmp"
    tmp.write_text(str(rc))
    os.replace(tmp, meta / "exit_code")
    shutil.rmtree(meta / "tmp", ignore_errors=True)
    return 0


def r_clean(a) -> int:
    b = boop_home()
    jobs = all_jobs()
    running = [j["name"] for j in jobs if j["state"] == "running"]
    before = dir_gb(b)
    removed = []
    if a.everything:
        if running:
            emit({"ok": False, "why": "a job of ours runs: " + ", ".join(running)})
            return EXIT_REFUSED
        shutil.rmtree(b, ignore_errors=True)
        emit({"ok": True, "removed": "all of ~/boop", "freed_gb": before})
        return 0
    limit = time.time() - a.older_than_hours * 3600
    for j in jobs:
        if j["state"] == "running":
            continue
        if a.prefix and not j["name"].startswith(a.prefix):
            continue  # another session's job: its results may not be fetched yet
        jd = jobs_dir() / j["name"]
        mark = jd / META / "exit_code"
        t = (mark if mark.exists() else jd).stat().st_mtime
        if t <= limit:
            shutil.rmtree(jd, ignore_errors=True)
            removed.append(j["name"])
    if a.cache:
        shutil.rmtree(b / "cache", ignore_errors=True)
    after = dir_gb(b)
    emit({"ok": True, "removed_jobs": removed, "cache_removed": bool(a.cache), "boop_gb": after,
          "freed_gb": round(before - after, 2), "kept_running": running})
    return 0


def r_setup(a) -> int:
    """Make the folders and the pinned files, then start the install as a guarded job."""
    b = boop_home()
    for d in ("bin", "jobs", "cache/uv", "cache/npm", "python", "pw", "node"):
        (b / d).mkdir(parents=True, exist_ok=True)
    (b / "requirements.txt").write_text(REQUIREMENTS, encoding="utf-8")
    (b / "node" / "package.json").write_text(json.dumps(NODE_PACKAGE, indent=1) + "\n", encoding="utf-8")
    name = "setup-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    lim = LIMITS[a.mac]
    rc, res = launch(name, a.mac, [SYS_PY, str(Path.home() / REMOTE_SELF), "remote", "install"],
                     lim["threads"], lim["mem_mb"], 60, io.BytesIO(_empty_tar()))
    emit(res)
    return rc


def _empty_tar() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w"):
        pass
    return buf.getvalue()


def _sh(argv, cwd=None) -> None:
    print("$ " + " ".join(shlex.quote(str(x)) for x in argv), flush=True)
    subprocess.run([str(x) for x in argv], cwd=cwd, check=True)


def r_install(a) -> int:
    """Runs inside a guarded job (setup): the venv, the pinned packages, Playwright and Chromium."""
    b = boop_home()
    uv = shutil.which("uv", path=os.environ.get("PATH"))
    npm = shutil.which("npm", path=os.environ.get("PATH"))
    if not uv or not npm:
        print(f"missing tools: uv={uv} npm={npm}", flush=True)
        return 1
    py = b / "venv" / "bin" / "python"
    ok = False
    if py.exists():
        r = subprocess.run([str(py), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                           capture_output=True, text=True)
        ok = r.stdout.strip() == PYTHON_VERSION
    if not ok:
        shutil.rmtree(b / "venv", ignore_errors=True)
        _sh([uv, "venv", "--python", PYTHON_VERSION, b / "venv"])
    _sh([uv, "pip", "sync", "--python", py, b / "requirements.txt"])
    _sh([npm, "install", "--no-audit", "--no-fund", "--omit=dev"], cwd=str(b / "node"))
    _sh([b / "node" / "node_modules" / ".bin" / "playwright", "install", "chromium"], cwd=str(b / "node"))
    check = ("import sys, numpy, scipy, torch; print('python', sys.version.split()[0], 'numpy', numpy.__version__, "
             "'scipy', scipy.__version__, 'torch', torch.__version__, 'mps', torch.backends.mps.is_available())")
    _sh([py, "-c", check])
    r = subprocess.run([uv, "pip", "freeze", "--python", str(py)], capture_output=True, text=True, check=True)
    (b / "freeze.txt").write_text(r.stdout, encoding="utf-8")
    print("installed: " + str(b), flush=True)
    return 0


def remote_main(argv) -> int:
    # Before the parse: a newer caller can send arguments that this copy does not know.
    if argv[:1] == ["--expect"] and len(argv) > 2 and argv[2] not in ("_runner", "install") and argv[1] != self_sha():
        sys.stderr.write("STALE: the copy of mac_job.py on this Mac is not the caller's\n")
        return EXIT_STALE
    ap = argparse.ArgumentParser(prog="mac_job.py remote")
    ap.add_argument("--expect", default="")
    sub = ap.add_subparsers(dest="sub", required=True)
    sub.add_parser("status").add_argument("--mac", choices=sorted(LIMITS), required=True)
    for n in ("has", "stop", "_runner"):
        sub.add_parser(n).add_argument("name")
    p = sub.add_parser("launch")
    p.add_argument("name")
    p.add_argument("--mac", choices=sorted(LIMITS), required=True)
    p.add_argument("--threads", type=int, required=True)
    p.add_argument("--mem-mb", type=int, required=True)
    p.add_argument("--max-minutes", type=int, required=True)
    p = sub.add_parser("log")
    p.add_argument("name")
    p.add_argument("--tail", type=int, default=60)
    p = sub.add_parser("wait")
    p.add_argument("name")
    p.add_argument("--seconds", type=int, default=3600)
    p = sub.add_parser("pack")
    p.add_argument("name")
    p.add_argument("subpath")
    p = sub.add_parser("clean")
    p.add_argument("--older-than-hours", type=float, default=24.0)
    p.add_argument("--cache", action="store_true")
    p.add_argument("--everything", action="store_true")
    p.add_argument("--prefix", default="")
    p = sub.add_parser("setup")
    p.add_argument("--mac", choices=sorted(LIMITS), required=True)
    sub.add_parser("install")
    head, command = split_command(argv)
    a = ap.parse_args(head)
    a.command = command
    if a.expect and a.expect != self_sha() and a.sub not in ("_runner", "install"):
        sys.stderr.write("STALE: the copy of mac_job.py on this Mac is not the caller's\n")
        return EXIT_STALE
    fn = {"status": r_status, "has": r_has, "launch": r_launch, "log": r_log, "wait": r_wait, "pack": r_pack,
          "stop": r_stop, "clean": r_clean, "setup": r_setup, "install": r_install, "_runner": r_runner}[a.sub]
    return fn(a)


# --------------------------------------------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("status")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("setup")
    p.add_argument("--mac", choices=ORDER, required=True)
    p = sub.add_parser("run")
    p.add_argument("--mac", choices=ORDER + ("auto",), default="auto")
    p.add_argument("--name", required=True)
    p.add_argument("--push", action="append", default=[], help="a project folder or file (repeat)")
    p.add_argument("--threads", type=int, default=0, help="default and most: m6 6, mac1 2")
    p.add_argument("--mem-mb", type=int, default=0, help="memory cap (default and most: m6 5120, mac1 3072)")
    p.add_argument("--max-minutes", type=int, default=DEFAULT_MINUTES)
    for n in ("log", "wait", "fetch", "stop"):
        p = sub.add_parser(n)
        p.add_argument("name")
        p.add_argument("--mac", choices=ORDER, default=None, help="default: find the job on each Mac")
        if n == "log":
            p.add_argument("--tail", type=int, default=60)
        if n == "wait":
            p.add_argument("--minutes", type=float, default=60.0)
        if n == "fetch":
            p.add_argument("subpath")
            p.add_argument("local_dir")
    p = sub.add_parser("clean")
    p.add_argument("--mac", choices=ORDER, default=None)
    p.add_argument("--older-than-hours", type=float, default=24.0)
    p.add_argument("--cache", action="store_true", help="also the uv and npm download caches")
    p.add_argument("--everything", action="store_true", help="all of ~/boop (no job of ours may run)")
    p.add_argument("--prefix", default="", type=_prefix,
                   help="only finished jobs whose name starts with this: use it to delete only your own jobs")
    p.add_argument("--all-sessions", action="store_true",
                   help="the finished jobs of every session (their results may not be fetched yet)")
    return ap


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["remote"]:
        return remote_main(argv[1:])
    head, command = split_command(argv)
    a = build_parser().parse_args(head)
    a.command = command
    fn = {"status": cmd_status, "setup": cmd_setup, "run": cmd_run, "log": cmd_log, "wait": cmd_wait,
          "fetch": cmd_fetch, "stop": cmd_stop, "clean": cmd_clean}[a.cmd]
    try:
        return fn(a)
    except (ValueError, RuntimeError) as e:
        print(f"mac_job: {e}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
