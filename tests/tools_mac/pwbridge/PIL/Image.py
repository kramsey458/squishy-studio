"""A stand-in for the part of Pillow that the Range proofs use, for the Mac lab (no Pillow there).

``Image.open(file)``: an 8-bit PNG (gray, RGB or RGBA, not interlaced), ``convert("RGB")``,
``np.asarray(image)``, ``Image.fromarray(array)`` and ``save(path)`` (PNG). A screenshot from the
Playwright stand-in (playwright/sync_api.py) comes already decoded, so open() does no work for it.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Any

import numpy as np

_SIG = b"\x89PNG\r\n\x1a\n"


def _decode_png(data: bytes) -> np.ndarray:
    if data[:8] != _SIG:
        raise ValueError("not a PNG")
    p = 8
    w = h = ct = 0
    idat = []
    while p < len(data):
        (n,) = struct.unpack(">I", data[p:p + 4])
        kind = data[p + 4:p + 8]
        body = data[p + 8:p + 8 + n]
        if kind == b"IHDR":
            w, h, depth, ct, _, _, inter = struct.unpack(">IIBBBBB", body)
            if depth != 8 or inter != 0:
                raise ValueError("only 8-bit PNGs that are not interlaced")
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
        p += 12 + n
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}.get(ct)
    if bpp is None:
        raise ValueError(f"PNG colour type {ct}")
    raw = np.frombuffer(zlib.decompress(b"".join(idat)), dtype=np.uint8)
    stride = w * bpp
    raw = raw[: h * (stride + 1)].reshape(h, stride + 1)
    out = np.zeros((h, stride), dtype=np.uint8)
    prev = np.zeros(stride, dtype=np.int32)
    for y in range(h):
        f = int(raw[y, 0])
        x = raw[y, 1:].astype(np.int32)
        if f == 0:
            cur = x
        elif f == 2:
            cur = (x + prev) & 0xFF
        else:
            # Sub, Average and Paeth use the pixel to the left: one pixel at a time
            cur = np.zeros(stride, dtype=np.int32)
            for i in range(stride):
                a = int(cur[i - bpp]) if i >= bpp else 0
                b = int(prev[i])
                c = int(prev[i - bpp]) if i >= bpp else 0
                if f == 1:
                    v = int(x[i]) + a
                elif f == 3:
                    v = int(x[i]) + ((a + b) >> 1)
                else:
                    pp = a + b - c
                    pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                    v = int(x[i]) + (a if pa <= pb and pa <= pc else b if pb <= pc else c)
                cur[i] = v & 0xFF
        out[y] = cur
        prev = cur
    img = out.reshape(h, w, bpp)
    return img[:, :, 0] if bpp == 1 else img


def _encode_png(a: np.ndarray) -> bytes:
    a = np.ascontiguousarray(a, dtype=np.uint8)
    if a.ndim == 2:
        ct, ch = 0, 1
    elif a.shape[2] == 3:
        ct, ch = 2, 3
    elif a.shape[2] == 4:
        ct, ch = 6, 4
    else:
        raise ValueError(f"shape {a.shape}")
    h, w = a.shape[:2]
    flat = a.reshape(h, w * ch)
    # Filter 2 (Up) on every row: each byte less the byte above it (a rendered picture packs smaller)
    rows = np.empty((h, w * ch + 1), dtype=np.uint8)
    rows[:, 0] = 2
    rows[0, 1:] = flat[0]
    rows[1:, 1:] = flat[1:] - flat[:-1]  # uint8 arithmetic wraps mod 256, as PNG wants

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    return (_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ct, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows.tobytes(), 6)) + chunk(b"IEND", b""))


class Image:
    def __init__(self, a: np.ndarray) -> None:
        self._a = a

    @property
    def size(self) -> tuple[int, int]:
        return int(self._a.shape[1]), int(self._a.shape[0])

    @property
    def mode(self) -> str:
        if self._a.ndim == 2:
            return "L"
        return {3: "RGB", 4: "RGBA"}[int(self._a.shape[2])]

    def convert(self, mode: str) -> "Image":
        if mode == self.mode:
            return Image(self._a)
        if mode == "RGB":
            if self._a.ndim == 2:
                return Image(np.repeat(self._a[:, :, None], 3, axis=2))
            return Image(self._a[:, :, :3].copy())
        raise ValueError(f"convert to {mode}")

    def __array__(self, dtype: Any = None, copy: Any = None) -> np.ndarray:
        return self._a if dtype is None else self._a.astype(dtype)

    def save(self, fp: Any, format: str | None = None) -> None:  # noqa: A002 - Pillow's name
        data = _encode_png(self._a)
        if hasattr(fp, "write"):
            fp.write(data)
        else:
            Path(fp).write_bytes(data)


def open(fp: Any) -> Image:  # noqa: A001 - Pillow's name
    data = fp.read() if hasattr(fp, "read") else Path(fp).read_bytes()
    try:
        from playwright.sync_api import decoded_pixels  # the Mac lab's stand-in

        got = decoded_pixels(data)
    except Exception:  # noqa: BLE001 - the real Playwright has no decode: decode here
        got = None
    if got is not None:
        w, h, rgb = got
        return Image(np.frombuffer(rgb, dtype=np.uint8).reshape(h, w, 3))
    return Image(_decode_png(data))


def fromarray(a: Any) -> Image:
    return Image(np.asarray(a))
