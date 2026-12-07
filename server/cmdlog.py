"""Structured server logging and protocol §4 command log + deterministic replay.

Privacy / repo hygiene (§4 & hard rules):
- Neither the command log nor the structured server log records absolute paths,
  user names, machine names, or personal data.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .protocol import CommandMsg, InputMsg, pack_command, pack_input


def utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class StructuredLogger:
    """Append-only JSONL structured log written under ``runs/``."""

    def __init__(self, log_path: Path | None) -> None:
        self._path = log_path
        self._fp: Any = None
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._fp = self._path.open("a", encoding="utf-8")

    def log(self, event: str, **fields: Any) -> None:
        if self._fp is None:
            return
        record: dict[str, Any] = {"ts": utc_iso(), "event": event, **fields}
        try:
            self._fp.write(json.dumps(record, separators=(",", ":"), default=str) + "\n")
            self._fp.flush()
        except OSError:
            pass

    def close(self) -> None:
        if self._fp is not None:
            try:
                self._fp.close()
            except OSError:
                pass
            self._fp = None


class CommandLogWriter:
    """Writes one JSON object per line to ``runs/sessions/<stamp>.cmdlog`` (§4)."""

    def __init__(
        self,
        sessions_dir: Path | None,
        *,
        seed: int,
        settings: dict[str, Any],
        build: str,
        backend: str,
        room: dict[str, list[float]] | None = None,
    ) -> None:
        self.path: Path | None = None
        self._fp: Any = None
        if sessions_dir is None:
            return
        sessions_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = sessions_dir / f"{stamp}-{os.getpid()}.cmdlog"
        self._fp = self.path.open("w", encoding="utf-8")
        header: dict[str, Any] = {
            "type": "header",
            "version": 1,
            "seed": int(seed),
            "settings": dict(settings),
            "build": str(build),
            "backend": str(backend),
        }
        if room is not None:
            # The room is fixed for the session; replay needs the same room (additive field).
            header["room"] = {"min": [float(v) for v in room["min"]], "max": [float(v) for v in room["max"]]}
        self._write(header)

    def _write(self, obj: dict[str, Any]) -> None:
        if self._fp is None:
            return
        try:
            self._fp.write(json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n")
            self._fp.flush()
        except OSError:
            pass

    def log_segment(self, *, tick: int, seed: int, settings: dict[str, Any], build: str) -> None:
        self._write(
            {
                "tick": int(tick),
                "type": "segment",
                "seed": int(seed),
                "settings": dict(settings),
                "build": str(build),
            }
        )

    def log_connect(self, *, tick: int) -> None:
        self._write({"tick": int(tick), "type": "connect"})

    def log_disconnect(self, *, tick: int, reason: str = "closed") -> None:
        self._write({"tick": int(tick), "type": "disconnect", "reason": reason})

    def log_input(self, *, tick: int, inp: InputMsg) -> None:
        self._write(
            {
                "tick": int(tick),
                "type": "INPUT",
                "seq": int(inp.seq),
                "client_ms": int(inp.client_ms),
                "ray_origin": [float(c) for c in inp.ray_origin],
                "ray_dir": [float(c) for c in inp.ray_dir],
                "cam_forward": [float(c) for c in inp.cam_forward],
                "depth_offset": float(inp.depth_offset),
                "buttons": int(inp.buttons),
                "modifiers": int(inp.modifiers),
                "tool": int(inp.tool),
                "view_frame": int(inp.view_frame),
                "pick_vertex": int(inp.pick_vertex),
                "pick_epoch": int(inp.pick_epoch),
            }
        )

    def log_command(self, *, tick: int, cmd: CommandMsg) -> None:
        self._write(
            {
                "tick": int(tick),
                "type": "COMMAND",
                "seq": int(cmd.seq),
                "payload": cmd.payload,
            }
        )

    def log_rollback(self, *, tick: int, cause: int, restored_frame: int) -> None:
        self._write(
            {
                "tick": int(tick),
                "type": "rollback",
                "cause": int(cause),
                "restored_frame": int(restored_frame),
            }
        )

    def close(self) -> None:
        if self._fp is not None:
            try:
                self._fp.close()
            except OSError:
                pass
            self._fp = None


def load_cmdlog(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Read a ``.cmdlog`` file into ``(header, entries)``."""
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        raise ValueError("Empty command log")
    header = json.loads(lines[0])
    entries = [json.loads(ln) for ln in lines[1:]]
    return header, entries


def entry_to_wire_bytes(entry: dict[str, Any]) -> bytes | None:
    """Re-encode an ``INPUT`` or ``COMMAND`` cmdlog entry into exact protocol v1 bytes."""
    etype = entry.get("type")
    if etype == "INPUT":
        inp = InputMsg(
            seq=int(entry["seq"]),
            client_ms=int(entry.get("client_ms", 0)),
            ray_origin=tuple(float(x) for x in entry["ray_origin"]),  # type: ignore[arg-type]
            ray_dir=tuple(float(x) for x in entry["ray_dir"]),  # type: ignore[arg-type]
            cam_forward=tuple(float(x) for x in entry["cam_forward"]),  # type: ignore[arg-type]
            depth_offset=float(entry.get("depth_offset", 0.0)),
            buttons=int(entry.get("buttons", 0)),
            modifiers=int(entry.get("modifiers", 0)),
            tool=int(entry.get("tool", 0)),
            view_frame=int(entry.get("view_frame", 0)),
            pick_vertex=int(entry.get("pick_vertex", 0xFFFFFFFF)),
            pick_epoch=int(entry.get("pick_epoch", 0)),
        )
        return pack_input(inp)
    if etype == "COMMAND":
        cmd = CommandMsg(seq=int(entry["seq"]), payload=dict(entry["payload"]))
        return pack_command(cmd)
    return None
