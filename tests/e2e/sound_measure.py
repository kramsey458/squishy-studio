#!/usr/bin/env python3
"""Render the recorded play sessions through the real client sound code and measure them.

Steps:
  1. `python tests/e2e/sound_sessions.py` records sessions A to D from the stand-in physics.
  2. This script serves the repo on 127.0.0.1, opens `tests/e2e/sound_render.html` in
     headless Chromium, renders each session (the full mix, and with --solo each layer on
     its own), writes 16-bit WAV files and measures them.

Numbers for each render:
  events_per_s     sound events started per second (one-shot sounds of SoundSynth plus
                   modal strikes; a strike within 5 ms of a one-shot start is part of that
                   sound, not a second event), mean over the session and the worst 1 s window
  lufs             integrated loudness, ITU-R BS.1770-4 (K-weighting, gates -70 LUFS and -10 LU)
  true_peak_dbtp   peak after 4x oversampling
  rms_dbfs         RMS over the whole render
  centroid_hz      spectral centroid of the whole render (Welch power spectrum)
  share_above_3k   share of the signal power above 3 kHz
  share_above_1k5  share of the signal power above 1.5 kHz (the screech of this mix sat at
                   1.5 to 2.5 kHz, so this number says more than the 3 kHz one)
  power_above_3k, power_above_1k5  the same as mean-square power (absolute, not a share:
                   a share also falls when a loud low drone is added)
  longest_tone_hf_ms  the longest continuous tone above 1.5 kHz: a spectral peak that is
                   15 dB or more over its neighbourhood, -60 dBFS or louder, tracked frame
                   to frame (1024-point frames, 5 ms hop; the number is a slight overestimate)
  max_voices       most one-shot SoundSynth voices that sound at once (after its voice cap)
  active_s         (continuous layers) seconds with the 10 ms RMS over -50 dBFS

Usage:
    python tests/e2e/sound_measure.py --label before [--sessions A,B,C,D] [--solo]
    python tests/e2e/sound_measure.py --table before,after     (Markdown table of two labels)
Results: out/sound/<label>/<session>[.<layer>].wav and out/sound/<label>/metrics.json.
"""
from __future__ import annotations

import argparse
import base64
import functools
import http.server
import json
import math
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np
from scipy import signal

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
OUT_ROOT = REPO_ROOT / "out" / "sound"
BENCH_FLAG = REPO_ROOT / "runs" / "BENCH_ACTIVE"
CONTINUOUS_LAYERS = ("stretch", "whoosh", "modal_contact", "vocal")
PAIR_S = 0.005

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".bin": "application/octet-stream",
    ".f32": "application/octet-stream",
}


class Handler(http.server.SimpleHTTPRequestHandler):
    def guess_type(self, path: Any) -> str:
        return MIME.get(Path(str(path)).suffix.lower(), "application/octet-stream")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass


def serve() -> tuple[http.server.ThreadingHTTPServer, int]:
    handler = functools.partial(Handler, directory=str(REPO_ROOT))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


# ---------------------------------------------------------------------------
# Measurements
# ---------------------------------------------------------------------------


def _biquad_shelf(fs: float) -> tuple[np.ndarray, np.ndarray]:
    g, q, fc = 3.99984385397, 0.7071752369554193, 1681.9744509555319
    a = 10 ** (g / 40.0)
    w0 = 2 * math.pi * fc / fs
    alpha = math.sin(w0) / (2 * q)
    c = math.cos(w0)
    sa = 2 * math.sqrt(a) * alpha
    b = [a * ((a + 1) + (a - 1) * c + sa), -2 * a * ((a - 1) + (a + 1) * c), a * ((a + 1) + (a - 1) * c - sa)]
    den = [(a + 1) - (a - 1) * c + sa, 2 * ((a - 1) - (a + 1) * c), (a + 1) - (a - 1) * c - sa]
    return np.array(b) / den[0], np.array(den) / den[0]


def _biquad_hp(fs: float) -> tuple[np.ndarray, np.ndarray]:
    q, fc = 0.5003270373253953, 38.13547087613982
    w0 = 2 * math.pi * fc / fs
    alpha = math.sin(w0) / (2 * q)
    c = math.cos(w0)
    b = [(1 + c) / 2, -(1 + c), (1 + c) / 2]
    den = [1 + alpha, -2 * c, 1 - alpha]
    return np.array(b) / den[0], np.array(den) / den[0]


def integrated_lufs(x: np.ndarray, fs: int) -> float:
    """BS.1770-4 integrated loudness of a (n, ch) float signal. -inf when all blocks are gated out."""
    b1, a1 = _biquad_shelf(fs)
    b2, a2 = _biquad_hp(fs)
    y = signal.lfilter(b2, a2, signal.lfilter(b1, a1, x, axis=0), axis=0)
    blk = int(0.4 * fs)
    hop = int(0.1 * fs)
    if y.shape[0] < blk:
        return float("-inf")
    starts = np.arange(0, y.shape[0] - blk + 1, hop)
    sq = y * y
    cs = np.concatenate([np.zeros((1, sq.shape[1])), np.cumsum(sq, axis=0)])
    z = (cs[starts + blk] - cs[starts]) / blk  # (nblk, ch) mean square
    zsum = z.sum(axis=1)
    with np.errstate(divide="ignore"):
        lk = -0.691 + 10 * np.log10(np.maximum(zsum, 1e-20))
    abs_gate = lk > -70.0
    if not np.any(abs_gate):
        return float("-inf")
    l_abs = -0.691 + 10 * math.log10(float(zsum[abs_gate].mean()))
    rel_gate = abs_gate & (lk > l_abs - 10.0)
    if not np.any(rel_gate):
        return float("-inf")
    return round(-0.691 + 10 * math.log10(float(zsum[rel_gate].mean())), 2)


def true_peak_dbtp(x: np.ndarray) -> float:
    peak = 0.0
    for ch in range(x.shape[1]):
        up = signal.resample_poly(x[:, ch], 4, 1)
        peak = max(peak, float(np.max(np.abs(up))) if up.size else 0.0)
    return round(20 * math.log10(peak), 2) if peak > 0 else float("-inf")


def spectrum_stats(x: np.ndarray, fs: int) -> tuple[float, float, float, float, float]:
    """(centroid Hz, share of power above 3 kHz, mean-square power above 3 kHz,
    share of power above 1.5 kHz, mean-square power above 1.5 kHz)."""
    mono = x.mean(axis=1)
    if not np.any(mono):
        return 0.0, 0.0, 0.0, 0.0, 0.0
    f, p = signal.welch(mono, fs=fs, nperseg=4096)
    tot = float(p.sum())
    if tot <= 0:
        return 0.0, 0.0, 0.0, 0.0, 0.0
    df = float(f[1] - f[0])
    hi = f >= 3000.0
    mid = f >= 1500.0
    return (
        round(float((f * p).sum() / tot), 1),
        round(float(p[hi].sum() / tot), 5),
        float(p[hi].sum() * df),
        round(float(p[mid].sum() / tot), 5),
        float(p[mid].sum() * df),
    )


def longest_hf_tone_ms(x: np.ndarray, fs: int, f_lo: float = 1500.0) -> tuple[float, float]:
    """Longest tracked tonal peak above f_lo, in ms, and its frequency."""
    mono = x.mean(axis=1)
    n = 1024
    hop = int(0.005 * fs)
    win = np.hanning(n)
    if mono.size < n:
        return 0.0, 0.0
    nfr = 1 + (mono.size - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(nfr)[:, None]
    frames = mono[idx] * win[None, :]
    mag = np.abs(np.fft.rfft(frames, axis=1)) * 2.0 / win.sum()
    freqs = np.fft.rfftfreq(n, 1.0 / fs)
    k_lo = int(np.searchsorted(freqs, f_lo))
    k_hi = int(np.searchsorted(freqs, min(16000.0, fs * 0.45)))
    db = 20 * np.log10(np.maximum(mag, 1e-9))
    # Neighbourhood median (+-32 bins) by a sliding median over frequency
    from scipy.ndimage import median_filter

    med = median_filter(db, size=(1, 65), mode="nearest")
    peak = (
        (db[:, 2:-2] > db[:, 1:-3]) & (db[:, 2:-2] >= db[:, 3:-1])
        & (db[:, 2:-2] > db[:, :-4]) & (db[:, 2:-2] >= db[:, 4:])
    )
    tonal = np.zeros_like(db, dtype=bool)
    tonal[:, 2:-2] = peak
    tonal &= (db >= -60.0) & (db - med >= 15.0)
    tonal[:, :k_lo] = False
    tonal[:, k_hi:] = False
    best = 0
    best_f = 0.0
    run = np.zeros(db.shape[1], dtype=np.int32)
    for i in range(nfr):
        cur = np.zeros(db.shape[1], dtype=np.int32)
        ks = np.nonzero(tonal[i])[0]
        for k in ks:
            lo = max(0, k - 2)
            prev = int(run[lo : k + 3].max())
            cur[k] = prev + 1
            if cur[k] > best:
                best = int(cur[k])
                best_f = float(freqs[k])
        run = cur
    return round(max(0, best - 1) * hop * 1000.0 / fs, 1), round(best_f, 1)


def active_seconds(x: np.ndarray, fs: int, floor_db: float = -50.0) -> float:
    hop = int(0.01 * fs)
    nfr = x.shape[0] // hop
    if nfr == 0:
        return 0.0
    env = np.sqrt((x[: nfr * hop] ** 2).mean(axis=1).reshape(nfr, hop).mean(axis=1))
    return round(float(np.sum(env > 10 ** (floor_db / 20.0))) * hop / fs, 2)


def rms_dbfs(x: np.ndarray) -> float:
    ms = float(np.mean(x * x))
    return round(10 * math.log10(ms), 2) if ms > 0 else float("-inf")


def onset_times(x: np.ndarray, fs: int) -> list[float]:
    """Onsets of a continuous layer: the 10 ms RMS rises over -45 dBFS after 50 ms under -55 dBFS."""
    mono = np.abs(x).max(axis=1)
    hop = int(0.01 * fs)
    nfr = mono.size // hop
    if nfr == 0:
        return []
    env = np.sqrt(np.mean((x[: nfr * hop] ** 2).mean(axis=1).reshape(nfr, hop), axis=1))
    with np.errstate(divide="ignore"):
        db = 20 * np.log10(np.maximum(env, 1e-9))
    out = []
    quiet = 5
    for i, v in enumerate(db):
        if v < -55.0:
            quiet += 1
        elif v > -45.0 and quiet >= 5:
            out.append(i * hop / fs)
            quiet = 0
        elif v >= -55.0:
            quiet = 0
    return out


def rate_stats(times: list[float], duration: float) -> tuple[float, int]:
    if not times:
        return 0.0, 0
    ts = np.sort(np.asarray(times))
    worst = int(np.max(np.searchsorted(ts, ts + 1.0 - 1e-9, side="left") - np.arange(ts.size)))
    return round(ts.size / max(1e-6, duration), 2), worst


def measure(x: np.ndarray, fs: int) -> dict[str, Any]:
    c, share, p_hi, share_mid, p_mid = spectrum_stats(x, fs)
    tone_ms, tone_hz = longest_hf_tone_ms(x, fs)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    return {
        "lufs": integrated_lufs(x, fs),
        "true_peak_dbtp": true_peak_dbtp(x),
        "sample_peak": round(peak, 4),
        "clipped_samples": int(np.sum(np.abs(x) >= 0.999)),
        "rms_dbfs": rms_dbfs(x),
        "centroid_hz": c,
        "share_above_3k": share,
        "power_above_3k": p_hi,
        "share_above_1k5": share_mid,
        "power_above_1k5": p_mid,
        "active_s": active_seconds(x, fs),
        "longest_tone_hf_ms": tone_ms,
        "longest_tone_hf_hz": tone_hz,
    }


def write_wav(path: Path, x: np.ndarray, fs: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(np.round(x * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(x.shape[1])
        w.setsampwidth(2)
        w.setframerate(fs)
        w.writeframes(pcm.tobytes())


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def render(page: Any, session: str, solo: str | None, opts: dict[str, Any] | None) -> dict[str, Any]:
    res = page.evaluate(
        "(a) => window.renderSession(a)",
        {"session": session, "solo": solo, "opts": opts or {}},
    )
    raw = base64.b64decode(res.pop("pcmBase64"))
    x = np.frombuffer(raw, dtype="<f4").reshape(-1, 2).astype(np.float64)
    res["x"] = x
    return res


def summarize(res: dict[str, Any], duration: float, layer: str | None) -> dict[str, Any]:
    fs = res["sampleRate"]
    x = res["x"]
    m = measure(x, fs)
    starts = res["starts"]
    strikes = res["modalStrikes"]
    start_ts = np.sort(np.asarray([s["t"] for s in starts], dtype=np.float64))

    def paired(t: float) -> bool:
        if start_ts.size == 0:
            return False
        k = int(np.searchsorted(start_ts, t))
        near = [abs(start_ts[j] - t) for j in (k - 1, k) if 0 <= j < start_ts.size]
        return min(near) <= PAIR_S

    lone_strikes = [s["t"] for s in strikes if not paired(s["t"])]
    if layer is None:
        times = [s["t"] for s in starts] + lone_strikes
    elif layer == "modal_strike":
        times = [s["t"] for s in strikes]
    elif layer in CONTINUOUS_LAYERS:
        times = onset_times(x, fs)
    else:
        times = [s["t"] for s in starts if s["layer"] == layer]
    mean_rate, worst = rate_stats(times, duration)
    by_layer: dict[str, int] = {}
    for s in starts:
        by_layer[s["layer"]] = by_layer.get(s["layer"], 0) + 1
    if strikes:
        by_layer["modal_strike"] = len(strikes)
    m.update(
        {
            "events": len(times),
            "events_per_s": mean_rate,
            "events_worst_1s": worst,
            "max_voices": res.get("maxActiveVoices") if layer is None else None,
            "modal_strikes_lone": len(lone_strikes) if layer is None else None,
            "starts_by_layer": by_layer if layer is None else None,
            "render_wall_ms": res["renderWallMs"],
        }
    )
    return m


def _db(p: float) -> str:
    return f"{10 * math.log10(p):.1f}" if p and p > 0 else "-inf"


def table(labels: list[str]) -> str:
    """Markdown table of the full mix for each session and label. Numbers that an older
    metrics.json lacks are measured again from its WAV file."""
    cols = [
        ("events/s (worst 1 s)", lambda m: f"{m['events_per_s']} ({m['events_worst_1s']})"),
        ("voices", lambda m: str(m.get("max_voices"))),
        ("LUFS", lambda m: f"{m['lufs']}"),
        ("true peak dBTP", lambda m: f"{m['true_peak_dbtp']}"),
        ("power > 3 kHz dB", lambda m: _db(m["power_above_3k"])),
        ("share > 3 kHz", lambda m: f"{100 * m['share_above_3k']:.3f} %"),
        ("power > 1.5 kHz dB", lambda m: _db(m["power_above_1k5"])),
        ("longest tone > 1.5 kHz", lambda m: f"{m['longest_tone_hf_ms']:.0f} ms"),
    ]
    out = ["| session | mix | " + " | ".join(c[0] for c in cols) + " |", "|" + "---|" * (len(cols) + 2)]
    data = {lb: json.loads((OUT_ROOT / lb / "metrics.json").read_text()) for lb in labels}
    for session in "ABCD":
        for lb in labels:
            e = data[lb].get(session)
            if not e:
                continue
            m = dict(e["mix"])
            if "power_above_1k5" not in m:
                with wave.open(str(OUT_ROOT / lb / f"{session}.wav"), "rb") as w:
                    fs = w.getframerate()
                    x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, w.getnchannels())
                m.update(measure(x.astype(np.float64) / 32768.0, fs))
            out.append(f"| {session} | {lb} | " + " | ".join(c[1](m) for c in cols) + " |")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label")
    ap.add_argument("--table", help="print a Markdown table of these labels (comma list) and stop")
    ap.add_argument("--sessions", default="A,B,C,D")
    ap.add_argument("--solo", action="store_true", help="also render every layer on its own")
    ap.add_argument("--extra-sounds", choices=["default", "on", "off"], default="default")
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()
    if args.table:
        print(table([s.strip() for s in args.table.split(",") if s.strip()]))
        return 0
    if not args.label:
        ap.error("--label is needed to render")

    if BENCH_FLAG.exists() and (time.time() - BENCH_FLAG.stat().st_mtime) < 300:
        print("runs/BENCH_ACTIVE is fresh: no browser on this PC now.", file=sys.stderr)
        return 2

    from playwright.sync_api import sync_playwright

    opts: dict[str, Any] = {}
    if args.extra_sounds != "default":
        opts["extraSounds"] = args.extra_sounds == "on"

    out_dir = OUT_ROOT / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    metrics_path = out_dir / "metrics.json"
    results: dict[str, Any] = json.loads(metrics_path.read_text()) if metrics_path.exists() else {}
    httpd, port = serve()
    console_errors: list[str] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=not args.headed, args=["--autoplay-policy=no-user-gesture-required"])
            page = browser.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: console_errors.append(str(e)))
            page.set_default_timeout(600_000)
            url = f"http://127.0.0.1:{port}/tests/e2e/sound_render.html"
            for session in [s.strip().upper() for s in args.sessions.split(",") if s.strip()]:
                page.goto(url)
                page.wait_for_function("window.soundRenderReady === true", timeout=30_000)
                doc = json.loads((REPO_ROOT / "out" / "sound" / "sessions" / f"{session}.json").read_text())
                duration = float(doc["durationSec"])
                res = render(page, session, None, opts)
                write_wav(out_dir / f"{session}.wav", res["x"], res["sampleRate"])
                entry = {"mix": summarize(res, duration, None), "status": res["status"], "layers": {}}
                print(f"[{args.label}] {session} mix: {json.dumps(entry['mix'])}", flush=True)
                if args.solo:
                    present = set(entry["mix"]["starts_by_layer"].keys()) | set(CONTINUOUS_LAYERS)
                    layers = page.evaluate("() => window.SOUND_LAYERS")
                    for layer in layers:
                        if layer not in present:
                            continue
                        page.goto(url)
                        page.wait_for_function("window.soundRenderReady === true", timeout=30_000)
                        r = render(page, session, layer, opts)
                        sm = summarize(r, duration, layer)
                        if sm["lufs"] == float("-inf") and sm["events"] == 0 and sm["rms_dbfs"] < -90:
                            continue
                        write_wav(out_dir / "layers" / f"{session}.{layer}.wav", r["x"], r["sampleRate"])
                        entry["layers"][layer] = sm
                        print(f"[{args.label}] {session} {layer}: {json.dumps(sm)}", flush=True)
                results[session] = entry
                metrics_path.write_text(json.dumps(results, indent=1, default=str))
            browser.close()
    finally:
        httpd.shutdown()
    results["_console_errors"] = console_errors[:50]
    metrics_path.write_text(json.dumps(results, indent=1, default=str))
    print(f"console errors: {len(console_errors)}")
    for e in console_errors[:10]:
        print("  ", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
