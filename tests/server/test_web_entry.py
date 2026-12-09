"""Tests for server/web_entry.py (the web preview driver) under plain CPython.

The web preview runs WebSession in Pyodide. These tests check, with no
browser and no network:
- the import closure has no socket, thread or asyncio module of the server,
- the bytes of a session are the same as those of the live server path
  (GameServer's order of ServerCore calls) for the same clock,
- the loading STATUS frames, close codes, reconnects and grab/throw work,
- scripts/build_preview.py makes a complete, deterministic bundle.
"""
from __future__ import annotations

import ast
import itertools
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
E2E_DIR = REPO_ROOT / "tests" / "e2e"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (str(REPO_ROOT), str(E2E_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import protocol_ref as ref  # noqa: E402
import server.core as core_mod  # noqa: E402
import server.web_entry as web_entry_mod  # noqa: E402
from server.core import ServerConfig, ServerCore  # noqa: E402
from server.protocol import (  # noqa: E402
    BTN_ACT,
    CLOSE_LIMIT_OR_MALFORMED,
    CLOSE_VERSION,
    MSG_HELLO,
    MSG_SCENE,
    MSG_SNAPSHOT,
    MSG_STATUS,
    MSG_TOPOLOGY,
    MSG_VERTEX_ATTR,
    CommandMsg,
    InputMsg,
    pack_command,
    pack_input,
    pack_json,
    unpack_header,
)
from server.toy_backend import ToyBackend  # noqa: E402
from server.web_entry import STANDIN_NOTICE, WebSession, pack_frames, unpack_frames  # noqa: E402

import build_preview  # noqa: E402


class FakeClock:
    """Replaces server.core's ``time`` module: every call moves 1 ms forward."""

    def __init__(self) -> None:
        self._n = itertools.count()

    def _next(self) -> float:
        return 1000.0 + next(self._n) * 0.001

    def monotonic(self) -> float:
        return self._next()

    def perf_counter(self) -> float:
        return self._next()


def _inp(seq: int, *, buttons: int = 0, ray_origin=(0.0, 0.35, 1.2), ray_dir=(0.0, -0.08, -1.0),
         pick_vertex: int = 0xFFFFFFFF, pick_epoch: int = 0) -> bytes:
    return pack_input(
        InputMsg(
            seq=seq,
            client_ms=seq * 16,
            ray_origin=ray_origin,
            ray_dir=ray_dir,
            cam_forward=(0.0, -0.08, -1.0),
            depth_offset=0.0,
            buttons=buttons,
            modifiers=0,
            tool=0,
            view_frame=0,
            pick_vertex=pick_vertex,
            pick_epoch=pick_epoch,
        )
    )


def _types(frames: list[bytes]) -> list[int]:
    return [unpack_header(f)[1] for f in frames]


def _payload(frame: bytes) -> dict:
    return ref.unpack_json(frame)[2]


def _snapshots(frames: list[bytes]) -> list[object]:
    return [ref.unpack_snapshot(f) for f in frames if unpack_header(f)[1] == MSG_SNAPSHOT]


# ---------------------------------------------------------------------------
# Import isolation
# ---------------------------------------------------------------------------


def test_closure_has_no_socket_runtime() -> None:
    closure = build_preview.server_closure()
    required = {"backend", "cmdlog", "core", "protocol", "toy_backend", "web_entry"}
    assert required.issubset(set(closure)), closure
    assert not (set(closure) & {"__init__", "__main__", "runtime", "transport"}), closure
    for name in closure:
        tree = ast.parse((REPO_ROOT / "server" / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods = [node.module]
            for m in mods:
                assert m.split(".")[0] not in {"asyncio", "threading", "socket", "selectors"}, (name, m)


def test_imports_without_package_init() -> None:
    """The worker's way to import: `server` as a bare namespace, no __init__.py."""
    code = (
        "import sys, types\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "pkg = types.ModuleType('server'); pkg.__path__ = [" + repr(str(REPO_ROOT / "server")) + "]\n"
        "sys.modules['server'] = pkg\n"
        "import server.web_entry as w\n"
        "s = w.WebSession(" + repr(str(REPO_ROOT)) + ")\n"
        "s.connect(); s.initialize(); assert s.phase == 'ready'\n"
        "bad = [m for m in ('asyncio', 'socket', 'selectors', 'server.runtime', 'server.transport') if m in sys.modules]\n"
        "print('BAD=' + ','.join(bad))\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert "BAD=\n" in out.stdout, out.stdout


def test_the_bundle_has_the_data_that_the_launch_zone_reads(tmp_path: Path) -> None:
    """The launcher's gauge draws its hurt zone from server/range_launch_load.json. With only the
    files that the build ships (the import closure and its data files), the zone is there.
    (2026-12-09: the build shipped no data file, and the live page had no hurt zone.)"""
    closure = build_preview.server_closure()
    data = build_preview.server_data_files(closure)
    assert "range_launch_load.json" in data, data
    pkg = tmp_path / "server"
    pkg.mkdir()
    for name in [f"{m}.py" for m in closure] + data:
        (pkg / name).write_bytes((REPO_ROOT / "server" / name).read_bytes())
    code = (
        "import sys, types\n"
        f"sys.path.insert(0, {str(tmp_path)!r})\n"
        f"pkg = types.ModuleType('server'); pkg.__path__ = [{str(pkg)!r}]\n"
        "sys.modules['server'] = pkg\n"
        "import server.range_launch as rl\n"
        "z = rl.launch_zone('cannon', 26.0)\n"
        "print('ZONE=' + ('none' if z is None else str(z['hurt'] < 1.0)))\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert "ZONE=True" in out.stdout, out.stdout


# ---------------------------------------------------------------------------
# Same bytes as the live server path
# ---------------------------------------------------------------------------


def _live_path(inputs: list[bytes], n_ticks: int, recv_clock: FakeClock) -> list[bytes]:
    """The calls GameServer makes on ServerCore for one client that connects while loading."""
    backend = ToyBackend(repo_root=REPO_ROOT, seed=1, build="web-preview", body2=True)  # as server/__main__.py
    cfg = ServerConfig(pace="wall", seed=1, pid_file=None, sessions_dir=None, log_file=None)
    core = ServerCore(backend, cfg)
    out = [pack_json(MSG_HELLO, core.hello_payload())]
    out.append(pack_json(MSG_STATUS, {"phase": "loading", "progress": 0.0,
                                      "detail": f"Starting {core.caps.backend_label}"}))

    def _progress(fraction: float, detail: str) -> None:
        out.append(pack_json(MSG_STATUS, {"phase": "loading",
                                          "progress": round(max(0.0, min(0.99, fraction)), 3),
                                          "detail": detail}))

    core.initialize(progress_cb=_progress)
    core.on_client_connect()
    out.extend(core.build_ready_burst())
    for i in range(n_ticks):
        if i < len(inputs):
            out.extend(core.enqueue_raw(inputs[i], recv_mono=recv_clock.monotonic()))
        bundle = core.step_tick_bundle()
        out.extend(bundle.reliable_frames)
        if bundle.snapshot is not None:
            out.append(core.encode_snapshot(bundle.snapshot))
    return out


def _web_path(inputs: list[bytes], n_ticks: int) -> list[bytes]:
    s = WebSession(REPO_ROOT, seed=1)
    out = s.connect()
    out.extend(s.initialize())
    for i in range(n_ticks):
        if i < len(inputs):
            frames, code = s.receive(inputs[i])
            assert code is None
            out.extend(frames)
        out.extend(s.tick())
    return out


def test_bytes_match_live_server_path(monkeypatch: pytest.MonkeyPatch) -> None:
    inputs = [_inp(1), _inp(2, buttons=BTN_ACT, pick_vertex=10, pick_epoch=1)]
    inputs += [_inp(3 + k, buttons=BTN_ACT, ray_origin=(0.0, 0.35 + 0.01 * k, 1.2)) for k in range(20)]
    inputs.append(_inp(30))
    inputs.append(pack_command(CommandMsg(seq=31, payload={"cmd": "set_preset", "preset": 2})))

    # ServerCore reads its own clock; the receive time comes from the caller
    # (the network thread in GameServer, web_entry here): one clock each.
    monkeypatch.setattr(core_mod, "time", FakeClock())
    live = _live_path(inputs, 40, FakeClock())
    monkeypatch.setattr(core_mod, "time", FakeClock())
    monkeypatch.setattr(web_entry_mod, "time", FakeClock())
    web = _web_path(inputs, 40)

    assert len(web) == len(live)
    assert _types(web) == _types(live)
    for i, (a, b) in enumerate(zip(web, live)):
        assert a == b, f"frame {i} (type 0x{unpack_header(a)[1]:02x}) differs"


# ---------------------------------------------------------------------------
# Lifecycle, close codes, grab and throw
# ---------------------------------------------------------------------------


def test_loading_then_ready_burst_and_offset() -> None:
    s = WebSession(REPO_ROOT, load_offset=0.85)
    first = s.connect()
    assert _types(first) == [MSG_HELLO, MSG_STATUS]
    hello = _payload(first[0])
    assert hello["backend_standin"] is True
    assert hello["protocol"] == 1
    status0 = _payload(first[1])
    assert status0["phase"] == "loading" and status0["progress"] == pytest.approx(0.85)

    emitted: list[bytes] = []
    held = s.initialize(emit=emitted.append)
    assert held == []
    types = _types(emitted)
    assert types[-4:] == [MSG_STATUS, MSG_SCENE, MSG_TOPOLOGY, MSG_VERTEX_ATTR]
    loading = [_payload(f) for f in emitted[:-4]]
    assert loading and all(p["phase"] == "loading" for p in loading)
    progresses = [p["progress"] for p in loading]
    assert progresses == sorted(progresses) and 0.85 <= progresses[0] and progresses[-1] < 1.0
    assert _payload(emitted[-4])["phase"] == "ready"

    snaps = _snapshots(s.tick())
    assert len(snaps) == 1


def test_reconnect_after_ready_sends_hello_and_burst() -> None:
    s = WebSession(REPO_ROOT)
    s.initialize()  # no client yet: nothing to send
    assert s.tick() == []
    s.connect()
    assert len(s.tick()) >= 1
    s.disconnect()
    assert s.tick() == []
    again = s.connect()
    assert _types(again) == [MSG_HELLO, MSG_STATUS, MSG_SCENE, MSG_TOPOLOGY, MSG_VERTEX_ATTR]


def test_range_parts_reach_a_client_that_connected_while_loading() -> None:
    """The web preview connects before the backend has loaded Boop: its HELLO has no part map, so
    the ready burst's SCENE carries it (the owner's fault of 2026-12-07: Boop never sat in the sling)."""
    s = WebSession(REPO_ROOT)
    first = s.connect()
    hello = _payload(first[0])
    assert hello["range"]["parts"]["surf_part"] == ""
    emitted: list[bytes] = []
    s.initialize(emit=emitted.append)
    scene = _payload([f for f in emitted if unpack_header(f)[1] == MSG_SCENE][-1])
    surf = scene["range"]["surf_part"]
    n_surf = len(s.core.backend._asset.surf_vert_ids)
    assert len(surf) == n_surf and set(surf) <= set("0123456")
    # A client that connects after the load has it in HELLO; SCENE goes on carrying it (another
    # client of the same server may still be without it)
    s.disconnect()
    again = s.connect()
    assert _payload(again[0])["range"]["parts"]["surf_part"] == surf
    assert _payload([f for f in again if unpack_header(f)[1] == MSG_SCENE][-1])["range"]["surf_part"] == surf


def test_close_codes() -> None:
    s = WebSession(REPO_ROOT)
    s.connect()
    s.initialize()
    assert s.receive(b"\x00" * 70000)[1] == CLOSE_LIMIT_OR_MALFORMED
    bad_version = bytearray(_inp(1))
    bad_version[0] = 9
    assert s.receive(bytes(bad_version))[1] == CLOSE_VERSION
    assert s.receive(b"\x01")[1] == CLOSE_LIMIT_OR_MALFORMED
    assert s.receive(_inp(1)[:40])[1] == CLOSE_LIMIT_OR_MALFORMED
    assert s.receive(_inp(2)) == ([], None)


def test_grab_and_throw_moves_boop() -> None:
    s = WebSession(REPO_ROOT)
    s.connect()
    s.initialize()
    for _ in range(30):
        s.tick()

    def com() -> tuple[float, float, float]:
        snap = _snapshots(s.tick())[-1]
        return tuple(snap.pos.reshape(-1, 3).mean(axis=0).tolist())  # type: ignore[attr-defined]

    rest = com()
    seq = 1
    s.receive(_inp(seq, buttons=BTN_ACT, pick_vertex=10, pick_epoch=1))
    for k in range(25):
        seq += 1
        s.receive(_inp(seq, buttons=BTN_ACT, ray_origin=(0.02 * k, 0.35 + 0.025 * k, 1.2)))
        s.tick()
    lifted = com()
    seq += 1
    s.receive(_inp(seq, buttons=0, ray_origin=(0.6, 1.0, 1.2)))
    for _ in range(10):
        s.tick()
    thrown = com()
    assert lifted[1] > rest[1] + 0.1, (rest, lifted)
    assert abs(thrown[0] - rest[0]) > 0.05 or thrown[1] > rest[1] + 0.1, (rest, thrown)


def test_packed_round_trip() -> None:
    frames = [b"", b"\x01\x02", bytes(range(200))]
    assert unpack_frames(pack_frames(frames)) == frames
    s = WebSession(REPO_ROOT)
    s.initialize()
    assert unpack_frames(s.connect_packed())[0] == s.connect()[0]
    blob, code = s.receive_packed(bytearray(_inp(1)))
    assert code == 0 and blob == b""


def test_jsnull_tick_across_range_exit_and_reset() -> None:
    """Pyodide maps JS null to JsNull (not None, raises TypeError on float())."""
    class _JsNull:
        def __bool__(self) -> bool:
            return False

    js_null = _JsNull()
    s = WebSession(REPO_ROOT, seed=1)
    s.connect()
    s.initialize()
    seq = 1
    for cmd_payload in (
        {"cmd": "range", "on": True},
        {"cmd": "range", "on": False},
        {"cmd": "range", "on": True},
        {"cmd": "reset"},
    ):
        seq += 1
        frames, code = s.receive(pack_command(CommandMsg(seq=seq, payload=cmd_payload)))
        assert code is None, (cmd_payload, code)
        for _ in range(3):
            blob = s.tick_packed(js_null, js_null)  # type: ignore[arg-type]
            assert isinstance(blob, bytes)
            assert s.phase == "ready"
            assert s.can_tick()
    assert isinstance(s.tick(js_null, js_null), list)  # type: ignore[arg-type]
    assert s.phase == "ready"


# ---------------------------------------------------------------------------
# Build script
# ---------------------------------------------------------------------------


def test_build_preview_bundle(tmp_path: Path) -> None:
    out_a = tmp_path / "a"
    out_b = tmp_path / "b"
    info = build_preview.build(out_a)
    build_preview.build(out_b)

    def listing(root: Path) -> dict[str, bytes]:
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}

    a, b = listing(out_a), listing(out_b)
    assert a == b, "the build is not deterministic"
    assert info["build"].startswith("web-preview-")
    for needed in (
        "index.html", ".nojekyll", "styles.css", "preview.css",
        "src/main.js", "src/connection.js", "src/preview_boot.js", "src/preview_worker.js", "src/local_socket.js",
        "vendor/three/three.module.min.js", "assets/boop_modes.bin",
        "py/manifest.json", "py/server/web_entry.py", "py/server/core.py", "py/assets/boop/boop.npz",
        "py/assets/boop/boop.json",
    ):
        assert needed in a, needed
    assert a[".nojekyll"] == b""
    assert not any(k.startswith("py/server/") and k.endswith(("runtime.py", "transport.py", "__init__.py")) for k in a)
    assert all(len(v) <= 20 * 1024 * 1024 for v in a.values())

    html = a["index.html"].decode("utf-8")
    assert STANDIN_NOTICE in html
    assert html.index("./src/preview_boot.js") < html.index("./src/main.js")
    # Every URL in the page is relative (GitHub Pages serves from a sub-path) or an inline data URI.
    for attr in ("src=", "href="):
        for chunk in html.split(attr)[1:]:
            url = chunk[1:].split(chunk[0], 1)[0]
            assert url.startswith(("./", "data:")), url

    manifest = json.loads(a["py/manifest.json"])
    for f in manifest["files"]:
        assert len(a["py/" + f["path"]]) == f["size"]

    # The page preloads its whole static module graph (the browser fetches it at once, not one
    # import level after the next). Workers and worklets load in their own contexts: no preload.
    preloads = [chunk.split('"', 1)[0] for chunk in html.split('<link rel="modulepreload" href="./')[1:]]
    assert preloads[:2] == ["src/preview_boot.js", "src/main.js"]
    for needed in ("src/range_mode.js", "src/range_look/index.js", "src/state.js", "vendor/three/three.core.min.js"):
        assert needed in preloads, needed
    assert len(preloads) == len(set(preloads))
    for m in preloads:
        assert m in a, m
        assert not m.endswith(("_worker.js", "_worklet.js")) and not m.startswith("src/webgpu"), m
    assert html.index('rel="modulepreload"') < html.index('<script type="module"')


def test_build_refuses_repo_root() -> None:
    with pytest.raises(build_preview.BuildError):
        build_preview.build(REPO_ROOT)
