"""A small stand-in for Playwright's Python sync API, for the Mac lab.

The Macs have Playwright for Node only (docs/worklog/mac-lab.md). The project's browser proofs are
Python. With ``tests/tools_mac/pwbridge`` first on PYTHONPATH, ``from playwright.sync_api import
sync_playwright`` gives this module: each call goes to ``pw_bridge.cjs`` (a Node process) as one JSON
line, and the answer comes back as one JSON line.

Only the calls that the Range proofs use are here: launch, new_context, new_page, on("console" |
"pageerror"), goto, wait_for_function, evaluate, click, screenshot, wait_for_timeout, mouse, keyboard,
locator (count, is_disabled, is_visible, inner_text, get_attribute, click), viewport_size and close.
On macOS the bridge runs the browser headless on Metal, which is the real GPU.

A screenshot also gives its pixels (decoded by the bridge), so the PIL stand-in next to this package
reads them with no PNG decode in Python (``PIL.Image.open`` looks them up by the PNG's bytes).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

__all__ = ["Error", "TimeoutError", "sync_playwright", "decoded_pixels"]

BRIDGE = Path(__file__).resolve().parents[1] / "pw_bridge.cjs"

# The pixels of the last screenshots, by the SHA-1 of their PNG bytes: (width, height, RGB bytes)
_PIXELS: dict[str, tuple[int, int, bytes]] = {}
_PIXELS_KEEP = 8


def decoded_pixels(png: bytes) -> tuple[int, int, bytes] | None:
    """The bridge's decode of a screenshot's PNG bytes, or None (the PIL stand-in uses it)."""
    return _PIXELS.get(hashlib.sha1(png).hexdigest())


class Error(Exception):
    """A Playwright error (as playwright.sync_api.Error)."""


class TimeoutError(Error):  # noqa: A001 - Playwright's own name
    """A Playwright timeout (as playwright.sync_api.TimeoutError)."""


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(p[:1].upper() + p[1:] for p in rest)


def _opts(kw: dict[str, Any]) -> dict[str, Any]:
    return {_camel(k): v for k, v in kw.items() if v is not None}


class _Bridge:
    def __init__(self) -> None:
        node = os.environ.get("PW_BRIDGE_NODE") or shutil.which("node") or "node"
        self.proc = subprocess.Popen(
            [node, str(BRIDGE)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,  # the bridge's own errors go to the job's log
            bufsize=1 << 20,
        )
        self.seq = 0
        self.lock = threading.Lock()
        self.pages: dict[int, "Page"] = {}

    def call(self, op: str, **kw: Any) -> Any:
        with self.lock:
            self.seq += 1
            msg = {"op": op, "seq": self.seq, **kw}
            assert self.proc.stdin is not None and self.proc.stdout is not None
            self.proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
        if not line:
            raise Error(f"the Playwright bridge stopped (op {op})")
        rep = json.loads(line)
        for ev in rep.get("events") or []:
            pg = self.pages.get(int(ev.get("page", 0)))
            if pg is not None:
                pg._emit(ev["type"], ev.get("data"))
        if not rep.get("ok"):
            text = str(rep.get("error"))
            raise (TimeoutError if rep.get("timeout") else Error)(text)
        return rep.get("result")

    def stop(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=30)
        except Exception:  # noqa: BLE001 - stop it hard
            self.proc.kill()


class ConsoleMessage:
    def __init__(self, data: dict[str, Any]) -> None:
        self.type = str(data.get("type", ""))
        self.text = str(data.get("text", ""))

    def __str__(self) -> str:
        return self.text


class Mouse:
    def __init__(self, page: "Page") -> None:
        self._p = page

    def _do(self, fn: str, *args: Any) -> None:
        self._p._b.call("mouse", id=self._p._id, fn=fn, args=list(args))

    def move(self, x: float, y: float, steps: int | None = None) -> None:
        self._do("move", float(x), float(y), _opts({"steps": steps}))

    def down(self, button: str | None = None, click_count: int | None = None) -> None:
        self._do("down", _opts({"button": button, "click_count": click_count}))

    def up(self, button: str | None = None, click_count: int | None = None) -> None:
        self._do("up", _opts({"button": button, "click_count": click_count}))

    def click(self, x: float, y: float, button: str | None = None, delay: float | None = None) -> None:
        self._do("click", float(x), float(y), _opts({"button": button, "delay": delay}))

    def wheel(self, delta_x: float, delta_y: float) -> None:
        self._do("wheel", float(delta_x), float(delta_y))


class Keyboard:
    def __init__(self, page: "Page") -> None:
        self._p = page

    def _do(self, fn: str, *args: Any) -> None:
        self._p._b.call("keyboard", id=self._p._id, fn=fn, args=list(args))

    def press(self, key: str, delay: float | None = None) -> None:
        self._do("press", key, _opts({"delay": delay}))

    def down(self, key: str) -> None:
        self._do("down", key)

    def up(self, key: str) -> None:
        self._do("up", key)

    def type(self, text: str, delay: float | None = None) -> None:
        self._do("type", text, _opts({"delay": delay}))


class Locator:
    def __init__(self, page: "Page", sel: str) -> None:
        self._p = page
        self._sel = sel

    def _do(self, fn: str, *args: Any) -> Any:
        return self._p._b.call("locator", id=self._p._id, sel=self._sel, fn=fn, args=list(args))

    def count(self) -> int:
        return int(self._do("count"))

    def is_disabled(self, timeout: float | None = None) -> bool:
        return bool(self._do("is_disabled", _opts({"timeout": timeout})))

    def is_visible(self) -> bool:
        return bool(self._do("is_visible"))

    def inner_text(self, timeout: float | None = None) -> str:
        return str(self._do("inner_text", _opts({"timeout": timeout})))

    def get_attribute(self, name: str, timeout: float | None = None) -> str | None:
        r = self._do("get_attribute", name, _opts({"timeout": timeout}))
        return None if r is None else str(r)

    def click(self, timeout: float | None = None) -> None:
        self._do("click", _opts({"timeout": timeout}))


class Page:
    def __init__(self, bridge: _Bridge, pid: int) -> None:
        self._b = bridge
        self._id = pid
        self._handlers: dict[str, list[Callable[[Any], Any]]] = {}
        self.mouse = Mouse(self)
        self.keyboard = Keyboard(self)
        bridge.pages[pid] = self

    def _emit(self, kind: str, data: Any) -> None:
        arg = ConsoleMessage(data) if kind == "console" else Error(str(data))
        for fn in self._handlers.get(kind, []):
            fn(arg)

    def on(self, event: str, fn: Callable[[Any], Any]) -> None:
        self._handlers.setdefault(event, []).append(fn)

    def goto(self, url: str, wait_until: str | None = None, timeout: float | None = None) -> None:
        self._b.call("goto", id=self._id, url=url, opts=_opts({"wait_until": wait_until, "timeout": timeout}))

    def wait_for_function(self, expression: str, arg: Any = None, timeout: float | None = None,
                          polling: Any = None) -> None:
        self._b.call("wait_for_function", id=self._id, js=expression, arg=arg,
                     opts=_opts({"timeout": timeout, "polling": polling}))

    def evaluate(self, expression: str, arg: Any = None) -> Any:
        return self._b.call("evaluate", id=self._id, js=expression, arg=arg)

    def click(self, selector: str, timeout: float | None = None) -> None:
        self._b.call("click", id=self._id, sel=selector, opts=_opts({"timeout": timeout}))

    def screenshot(self, path: str | None = None, full_page: bool | None = None,
                   clip: dict[str, float] | None = None) -> bytes:
        r = self._b.call("screenshot", id=self._id, opts=_opts({"full_page": full_page, "clip": clip}), decode=path is None)
        png = base64.b64decode(r["png"])
        raw = r.get("raw")
        if raw:
            if len(_PIXELS) >= _PIXELS_KEEP:
                _PIXELS.pop(next(iter(_PIXELS)))
            _PIXELS[hashlib.sha1(png).hexdigest()] = (int(raw["w"]), int(raw["h"]), base64.b64decode(raw["rgb"]))
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(png)
        return png

    def wait_for_timeout(self, ms: float) -> None:
        self._b.call("wait_for_timeout", id=self._id, ms=float(ms))

    def locator(self, selector: str) -> Locator:
        return Locator(self, selector)

    @property
    def viewport_size(self) -> dict[str, int] | None:
        return self._b.call("viewport", id=self._id)

    def close(self) -> None:
        self._b.call("close", id=self._id)
        self._b.pages.pop(self._id, None)


class BrowserContext:
    def __init__(self, bridge: _Bridge, cid: int) -> None:
        self._b = bridge
        self._id = cid

    def new_page(self) -> Page:
        return Page(self._b, int(self._b.call("new_page", id=self._id)))

    def close(self) -> None:
        self._b.call("close", id=self._id)


class Browser:
    def __init__(self, bridge: _Bridge, bid: int) -> None:
        self._b = bridge
        self._id = bid

    def new_context(self, viewport: dict[str, int] | None = None, **kw: Any) -> BrowserContext:
        return BrowserContext(self._b, int(self._b.call("new_context", id=self._id,
                                                        opts=_opts({"viewport": viewport, **kw}))))

    def new_page(self, viewport: dict[str, int] | None = None) -> Page:
        return self.new_context(viewport=viewport).new_page()

    def close(self) -> None:
        self._b.call("close", id=self._id)


class BrowserType:
    def __init__(self, bridge: _Bridge) -> None:
        self._b = bridge

    def launch(self, headless: bool = True, args: list[str] | None = None, **_: Any) -> Browser:
        return Browser(self._b, int(self._b.call("launch", headless=bool(headless), args=list(args or []))))


class Playwright:
    def __init__(self, bridge: _Bridge) -> None:
        self.chromium = BrowserType(bridge)


class _Manager:
    def __enter__(self) -> Playwright:
        self._b = _Bridge()
        return Playwright(self._b)

    def __exit__(self, *exc: Any) -> None:
        self._b.stop()


def sync_playwright() -> _Manager:
    return _Manager()
