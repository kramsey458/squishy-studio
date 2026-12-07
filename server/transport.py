"""HTTP + WebSocket transport layer with unified security & policy enforcement.

Supports BOTH:
- ``websockets`` (v14+ / v17.4 in WSL ``requirements/lock-full.txt``)
- ``aiohttp`` (v3.10+ in Windows ``.venv``)

Both adapters delegate every security check (Host, Origin, static path
containment, no symlinks, Cache-Control, binary-only WebSocket, message size &
rate limits, close codes 4001/4002/4004) to one shared policy layer so behavior
is identical regardless of which library is installed.
"""
from __future__ import annotations

import asyncio
import collections
import importlib.util
import json
import mimetypes
import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .protocol import (
    CLOSE_LIMIT_OR_MALFORMED,
    CLOSE_REPLACED,
    CLOSE_VERSION,
    MAX_CLIENT_MSG_BYTES,
    MAX_CLIENT_MSG_PER_SEC,
    ProtocolError,
    VersionMismatchError,
    unpack_header,
)


@dataclass(frozen=True, slots=True)
class HttpResponseData:
    status: int
    reason: str
    content_type: str
    body: bytes
    headers: tuple[tuple[str, str], ...] = ()


class HttpSecurityPolicy:
    """Shared §1.1 HTTP & WebSocket handshake security policy."""

    def __init__(
        self,
        *,
        port: int,
        client_dir: Path,
        allow_no_origin: bool,
        healthz_fn: Callable[[], dict[str, Any]],
    ) -> None:
        self.port = int(port)
        self.client_dir = Path(client_dir).resolve()
        self.allow_no_origin = bool(allow_no_origin)
        self._healthz_fn = healthz_fn
        self._allowed_hosts = frozenset({
            f"localhost:{self.port}",
            f"127.0.0.1:{self.port}",
        })
        self._allowed_origins = frozenset({
            f"http://localhost:{self.port}",
            f"http://127.0.0.1:{self.port}",
        })

    def check_host(self, host_header: str | None) -> bool:
        if not host_header:
            return False
        return host_header.strip().lower() in self._allowed_hosts

    def check_origin(self, origin_header: str | None) -> bool:
        if origin_header is None:
            return self.allow_no_origin
        val = origin_header.strip().lower()
        if val == "null":
            return False
        return val in self._allowed_origins

    def handle_http_get(self, path: str, host_header: str | None) -> HttpResponseData:
        if not self.check_host(host_header):
            return HttpResponseData(403, "Forbidden", "text/plain; charset=utf-8", b"Forbidden Host")

        clean_path = path.split("?", 1)[0]
        if clean_path == "/healthz":
            body = json.dumps(self._healthz_fn(), separators=(",", ":")).encode("utf-8")
            return HttpResponseData(
                200,
                "OK",
                "application/json",
                body,
                headers=(("Cache-Control", "no-cache"),),
            )

        rel = clean_path.lstrip("/")
        if not rel:
            rel = "index.html"

        # Reject null bytes, traversal segments, and any symlink component (§1.1)
        if "\x00" in rel or "\\" in rel:
            return HttpResponseData(403, "Forbidden", "text/plain; charset=utf-8", b"Forbidden")

        candidate = self.client_dir
        for part in Path(rel).parts:
            if part in ("", ".", ".."):
                return HttpResponseData(403, "Forbidden", "text/plain; charset=utf-8", b"Forbidden")
            candidate = candidate / part
            if candidate.is_symlink():
                return HttpResponseData(
                    403, "Forbidden", "text/plain; charset=utf-8", b"Symlinks forbidden"
                )

        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            return HttpResponseData(404, "Not Found", "text/plain; charset=utf-8", b"Not Found")

        try:
            resolved.relative_to(self.client_dir)
        except ValueError:
            return HttpResponseData(403, "Forbidden", "text/plain; charset=utf-8", b"Forbidden")

        if not resolved.is_file():
            return HttpResponseData(404, "Not Found", "text/plain; charset=utf-8", b"Not Found")

        ctype, _ = mimetypes.guess_type(str(resolved))
        suffix = resolved.suffix.lower()
        if suffix in (".js", ".mjs"):
            ctype = "application/javascript; charset=utf-8"
        elif suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif suffix == ".json":
            ctype = "application/json; charset=utf-8"
        elif not ctype:
            ctype = "application/octet-stream"

        return HttpResponseData(
            200,
            "OK",
            ctype,
            resolved.read_bytes(),
            headers=(("Cache-Control", "no-cache"),),
        )


class ClientConn(ABC):
    """Abstract single-client WebSocket connection."""

    @property
    @abstractmethod
    def closed(self) -> bool: ...

    @abstractmethod
    async def send_bytes(self, data: bytes, *, timeout: float) -> None: ...

    @abstractmethod
    async def close(self, code: int = 1000, reason: str = "") -> None: ...


WSHandlerCallback = Callable[[ClientConn, Callable[[], Awaitable[tuple[bool, bytes | None]]]], Awaitable[None]]


class BaseTransportServer(ABC):
    """Abstract HTTP + WebSocket loopback server bound to 127.0.0.1."""

    @property
    @abstractmethod
    def bound_port(self) -> int: ...

    @abstractmethod
    async def start(self) -> int: ...

    @abstractmethod
    async def stop(self) -> None: ...


# ---------------------------------------------------------------------------
# websockets v14+/v17 adapter (WSL default)
# ---------------------------------------------------------------------------

class _WebsocketsConn(ClientConn):
    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self._closed = False

    @property
    def closed(self) -> bool:
        if self._closed:
            return True
        state = getattr(self._ws, "state", None)
        if state is not None and getattr(state, "name", "") in ("CLOSING", "CLOSED"):
            return True
        return False

    async def send_bytes(self, data: bytes, *, timeout: float) -> None:
        await asyncio.wait_for(self._ws.send(data), timeout=timeout)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self._closed = True
        try:
            await self._ws.close(code=code, reason=reason)
        except Exception:
            pass


class WebsocketsTransportServer(BaseTransportServer):
    def __init__(
        self,
        *,
        port: int,
        policy_factory: Callable[[int], HttpSecurityPolicy],
        on_ws_connect: Callable[[ClientConn, Any], Awaitable[None]],
    ) -> None:
        self._requested_port = int(port)
        self._policy_factory = policy_factory
        self._on_ws_connect = on_ws_connect
        self._policy: HttpSecurityPolicy | None = None
        self._server: Any = None
        self._bound_port: int = 0

    @property
    def bound_port(self) -> int:
        return self._bound_port

    async def start(self) -> int:
        from websockets.asyncio.server import serve
        from websockets.datastructures import Headers
        from websockets.http11 import Response

        def process_request(_conn: Any, request: Any) -> Any:
            assert self._policy is not None
            host_hdr = request.headers.get("Host")
            path = request.path
            clean_path = path.split("?", 1)[0]

            # WebSocket upgrade route (/ws)
            upgrade = (request.headers.get("Upgrade") or "").strip().lower()
            if clean_path == "/ws" and upgrade == "websocket":
                if not self._policy.check_host(host_hdr):
                    return Response(403, "Forbidden", Headers({"Content-Type": "text/plain"}), b"Forbidden Host")
                origin_hdr = request.headers.get("Origin")
                if not self._policy.check_origin(origin_hdr):
                    return Response(403, "Forbidden", Headers({"Content-Type": "text/plain"}), b"Forbidden Origin")
                return None  # Allow upgrade

            if clean_path == "/ws":
                return Response(426, "Upgrade Required", Headers({"Content-Type": "text/plain"}), b"Upgrade Required")

            resp = self._policy.handle_http_get(path, host_hdr)
            hdrs = Headers({
                "Content-Type": resp.content_type,
                "Content-Length": str(len(resp.body)),
                "Connection": "close",
            })
            for k, v in resp.headers:
                hdrs[k] = v
            return Response(resp.status, resp.reason, hdrs, resp.body)

        async def ws_entry(ws: Any) -> None:
            conn = _WebsocketsConn(ws)

            async def recv_iter() -> Any:
                from websockets.exceptions import ConnectionClosed

                try:
                    async for msg in ws:
                        if isinstance(msg, (bytes, bytearray)):
                            yield True, bytes(msg)
                        else:
                            yield False, None
                except ConnectionClosed:
                    return

            await self._on_ws_connect(conn, recv_iter())

        self._server = await serve(
            ws_entry,
            "127.0.0.1",
            self._requested_port,
            compression=None,  # Binary snapshots: no permessage-deflate CPU overhead
            max_size=MAX_CLIENT_MSG_BYTES + 1024,
            process_request=process_request,
            ping_interval=20,
            ping_timeout=20,
        )
        sock = self._server.sockets[0]
        self._bound_port = int(sock.getsockname()[1])
        self._policy = self._policy_factory(self._bound_port)
        return self._bound_port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=3.0)
            except Exception:
                pass
            self._server = None


# ---------------------------------------------------------------------------
# aiohttp adapter (Windows .venv default)
# ---------------------------------------------------------------------------

class _AiohttpConn(ClientConn):
    def __init__(self, ws: Any) -> None:
        self._ws = ws

    @property
    def closed(self) -> bool:
        return bool(self._ws.closed)

    async def send_bytes(self, data: bytes, *, timeout: float) -> None:
        await asyncio.wait_for(self._ws.send_bytes(data), timeout=timeout)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if not self._ws.closed:
            try:
                await self._ws.close(code=code, message=reason.encode("utf-8"))
            except Exception:
                pass


class AiohttpTransportServer(BaseTransportServer):
    def __init__(
        self,
        *,
        port: int,
        policy_factory: Callable[[int], HttpSecurityPolicy],
        on_ws_connect: Callable[[ClientConn, Any], Awaitable[None]],
    ) -> None:
        self._requested_port = int(port)
        self._policy_factory = policy_factory
        self._on_ws_connect = on_ws_connect
        self._policy: HttpSecurityPolicy | None = None
        self._runner: Any = None
        self._bound_port: int = 0

    @property
    def bound_port(self) -> int:
        return self._bound_port

    async def start(self) -> int:
        from aiohttp import WSMsgType, web

        async def handle_http(request: web.Request) -> web.StreamResponse:
            assert self._policy is not None
            resp = self._policy.handle_http_get(request.raw_path, request.headers.get("Host"))
            headers = dict(resp.headers)
            # aiohttp expects content_type without charset parameter
            ctype = resp.content_type.split(";", 1)[0].strip()
            return web.Response(
                status=resp.status,
                body=resp.body,
                content_type=ctype,
                headers=headers,
            )

        async def handle_ws(request: web.Request) -> web.StreamResponse:
            assert self._policy is not None
            if not self._policy.check_host(request.headers.get("Host")):
                return web.Response(status=403, text="Forbidden Host")
            if not self._policy.check_origin(request.headers.get("Origin")):
                return web.Response(status=403, text="Forbidden Origin")

            ws = web.WebSocketResponse(
                max_msg_size=MAX_CLIENT_MSG_BYTES + 1024,
                compress=False,
                autoping=True,
                heartbeat=20.0,
            )
            await ws.prepare(request)
            conn = _AiohttpConn(ws)

            async def recv_iter() -> Any:
                async for msg in ws:
                    if msg.type == WSMsgType.BINARY:
                        yield True, bytes(msg.data)
                    elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED):
                        return
                    elif msg.type == WSMsgType.ERROR:
                        return
                    else:
                        yield False, None

            await self._on_ws_connect(conn, recv_iter())
            return ws

        app = web.Application()
        app.router.add_get("/healthz", handle_http)
        app.router.add_get("/ws", handle_ws)
        app.router.add_get("/", handle_http)
        app.router.add_get("/{tail:.*}", handle_http)

        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", self._requested_port)
        await site.start()
        # Retrieve actual bound port (important when requested_port == 0)
        sockets = getattr(site._server, "sockets", None)  # type: ignore[attr-defined]
        self._bound_port = int(sockets[0].getsockname()[1]) if sockets else self._requested_port
        self._policy = self._policy_factory(self._bound_port)
        return self._bound_port

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None


def create_transport(
    transport_kind: str,
    *,
    port: int,
    policy_factory: Callable[[int], HttpSecurityPolicy],
    on_ws_connect: Callable[[ClientConn, Any], Awaitable[None]],
) -> BaseTransportServer:
    """Instantiate the selected or auto-detected transport adapter."""
    kind = transport_kind.lower()
    if kind == "auto":
        if importlib.util.find_spec("websockets") is not None:
            kind = "websockets"
        elif importlib.util.find_spec("aiohttp") is not None:
            kind = "aiohttp"
        else:
            raise RuntimeError("Neither 'websockets' nor 'aiohttp' is installed")

    if kind == "websockets":
        return WebsocketsTransportServer(
            port=port, policy_factory=policy_factory, on_ws_connect=on_ws_connect
        )
    if kind == "aiohttp":
        return AiohttpTransportServer(
            port=port, policy_factory=policy_factory, on_ws_connect=on_ws_connect
        )
    raise ValueError(f"Unknown transport: {transport_kind!r}")


class InboundRateLimiter:
    """Sliding 1-second message rate limiter (§1.1: <= 240 messages/sec)."""

    def __init__(self, max_per_sec: int = MAX_CLIENT_MSG_PER_SEC) -> None:
        self._max = max_per_sec
        self._times: collections.deque[float] = collections.deque()

    def allow(self, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        self._times.append(t)
        cutoff = t - 1.0
        while self._times and self._times[0] < cutoff:
            self._times.popleft()
        return len(self._times) <= self._max


def prevalidate_ws_frame(raw: bytes) -> int | None:
    """Fast check on network thread before crossing to sim thread.

    Returns close code (4002 or 4004) on violation, or ``None`` if valid.
    """
    if len(raw) > MAX_CLIENT_MSG_BYTES:
        return CLOSE_LIMIT_OR_MALFORMED
    try:
        unpack_header(raw)
        return None
    except VersionMismatchError:
        return CLOSE_VERSION
    except ProtocolError:
        return CLOSE_LIMIT_OR_MALFORMED
