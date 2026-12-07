"""Squishy Studio real-time game server (docs/PROTOCOL.md v1).

Public entry points:
- ``GameServer`` and ``ServerConfig`` for running the live HTTP/WebSocket server.
- ``ServerCore`` for in-process deterministic stepping (``handle(bytes)``).
- ``PhysicsBackend`` and its data contracts in ``server.backend``.
- ``ToyBackend`` (CPU-only clustered shape-matching stand-in).
"""
from __future__ import annotations

from .backend import (
    BackendCapabilities,
    BackendSceneState,
    ButtonEdges,
    CommandOutcome,
    PhysicsBackend,
    PickFrame,
    PropPose,
    TickOutput,
    ValidatedInput,
)
from .core import ServerConfig, ServerCore
from .runtime import GameServer
from .toy_backend import ToyBackend

__all__ = [
    "BackendCapabilities",
    "BackendSceneState",
    "ButtonEdges",
    "CommandOutcome",
    "GameServer",
    "PhysicsBackend",
    "PickFrame",
    "PropPose",
    "ServerConfig",
    "ServerCore",
    "TickOutput",
    "ToyBackend",
    "ValidatedInput",
]
