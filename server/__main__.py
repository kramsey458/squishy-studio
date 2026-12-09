"""CLI entry point for the Squishy Studio server (``python -m server``).

Implements the full process contract of ``docs/PROTOCOL.md`` §5:
  --port N
  --pace wall|free|step          (default: wall)
  --test-commands
  --allow-no-origin
  --seed N
  --client-dir PATH              (default: client/)
Plus operational options:
  --position-encoding f32|u16    (default: f32)
  --backend toy                  (default: toy; nedo wired in M1)
  --pid-file PATH / --no-pid-file
  --loading-ms N
  --transport auto|websockets|aiohttp
"""
from __future__ import annotations

import argparse
import asyncio
import signal
import sys
from pathlib import Path
from typing import Any

from .core import ServerConfig
from .protocol import room_box
from .runtime import GameServer
from .toy_backend import ToyBackend


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    root = _repo_root()
    ap = argparse.ArgumentParser(
        prog="python -m server",
        description="Squishy Studio real-time physics server (Protocol v1)",
    )
    ap.add_argument(
        "--port",
        type=int,
        default=None,
        help="TCP port on 127.0.0.1 (omit for §1.1 auto: dead server.json -> 47800 -> free; 0 = ephemeral)",
    )
    ap.add_argument(
        "--pace",
        choices=("wall", "free", "step"),
        default="wall",
        help="Tick pacing mode (default: wall)",
    )
    ap.add_argument(
        "--test-commands",
        action="store_true",
        help="Enable protocol §3.2 test_* commands",
    )
    ap.add_argument(
        "--allow-no-origin",
        action="store_true",
        help="Allow WebSocket connections without an Origin header (scripted tests only)",
    )
    ap.add_argument("--seed", type=int, default=1, help="Deterministic RNG seed")
    ap.add_argument(
        "--client-dir",
        type=str,
        default=str(root / "client"),
        help="Static client directory to serve at / (default: client/)",
    )
    ap.add_argument(
        "--position-encoding",
        choices=("f32", "u16"),
        default="f32",
        help="Default SNAPSHOT position encoding (default: f32)",
    )
    ap.add_argument(
        "--backend",
        choices=("toy", "nedo"),
        default="toy",
        help="Physics backend implementation (default: toy CPU stand-in; nedo: the GPU solver)",
    )
    ap.add_argument(
        "--pid-file",
        type=str,
        default=str(root / "runs" / "server.json"),
        help="Path to PID file (default: runs/server.json)",
    )
    ap.add_argument(
        "--no-pid-file",
        action="store_true",
        help="Do not write or touch runs/server.json",
    )
    ap.add_argument(
        "--no-cmdlog",
        action="store_true",
        help="Disable command log recording (for synthetic benchmarks)",
    )
    ap.add_argument(
        "--loading-ms",
        type=int,
        default=0,
        help="Optional simulated loading duration in ms for ToyBackend",
    )
    ap.add_argument(
        "--transport",
        choices=("auto", "websockets", "aiohttp"),
        default="auto",
        help="HTTP/WS transport adapter (default: auto)",
    )
    ap.add_argument(
        "--room",
        default=None,
        metavar="WIDTH,HEIGHT",
        help="Room width and height in m for this session, e.g. 1.3,2.4 "
        "(width 1.3-2.4, height 1.5-2.6, depth 1.6; default: the protocol default room 2.4,1.5)",
    )
    return ap.parse_args(argv)


def _room_arg(text: str | None) -> tuple[Any, Any]:
    if text is None:
        return None, None
    parts = [v.strip() for v in str(text).split(",")]
    if len(parts) != 2:
        raise SystemExit("--room needs WIDTH,HEIGHT in m, e.g. 1.3,2.4")
    try:
        return room_box(float(parts[0]), float(parts[1]))
    except ValueError as exc:
        raise SystemExit(f"--room: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root = _repo_root()

    room_min, room_max = _room_arg(args.room)
    if args.backend == "toy":
        backend = ToyBackend(
            repo_root=root,
            seed=args.seed,
            loading_ms=args.loading_ms,
            room_min=room_min,
            room_max=room_max,
            body2=True,  # the room's body (server/body2.py); the Range keeps Body 1
        )
    elif args.backend == "nedo":
        from .nedo_backend import NedoBackend  # the GPU libraries load only for this backend

        backend = NedoBackend(repo_root=root, seed=args.seed, room_min=room_min, room_max=room_max)
    else:
        raise ValueError(f"Unsupported backend: {args.backend}")

    cfg = ServerConfig(
        port=args.port,
        pace=args.pace,
        test_commands=bool(args.test_commands),
        allow_no_origin=bool(args.allow_no_origin),
        seed=int(args.seed),
        client_dir=Path(args.client_dir).resolve(),
        position_encoding=args.position_encoding,
        pid_file=None if args.no_pid_file else Path(args.pid_file).resolve(),
        sessions_dir=None if args.no_cmdlog else (root / "runs" / "sessions"),
        log_file=root / "runs" / "server.log",
        transport=args.transport,
    )

    server = GameServer(backend, cfg)

    def _on_signal(_sig: int, _frame: Any) -> None:
        server.request_shutdown()

    signal.signal(signal.SIGINT, _on_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _on_signal)

    try:
        asyncio.run(server.run_forever())
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print(f"ERROR: failed to bind 127.0.0.1:{args.port}: {exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
