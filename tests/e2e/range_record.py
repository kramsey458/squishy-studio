#!/usr/bin/env python3
"""Proof 3 of docs/RANGE.md section 9: a recording of the Range with its sound (60 to 90 s).

The script starts the server, opens the page in headless Chromium at 1280x720 (--size) with a video
recording, records the page's own sound mix (the sound engine's last node, through the test hook
`window.__squishyRange.startAudioRecording`), and plays stages 1, 2, 3 and 6 as a new player
would: a soft try, the clear, a buy, Next; a knock-out on stage 2 for the contrast; the Cannon on
stage 3; a soft try and the clear on stage 6 with its proof kit (the test hook `range_kit`, no money). Then ffmpeg joins the
picture and the sound into one MP4 and cuts the page's load.

The headless browser renders with SwiftShader on the CPU, and the video is the browser's screen
cast: its frame rate is lower than a GPU's. The sound is the real mix of the page.

The sound check: the sound engine logs each sound that starts (the contact sounds and the Range's
own). The report gives the starts in each second of the recording and the most in any one second
(the sound budget: at most 6), by kind.

``--clip pulls``: a light, a middle and a full pull on each launcher (the Sling on stage 2, the
Spring Cannon on stage 4), each by a slow real mouse drag: the light and the full pull back as a
sling, the middle one points where he goes. It shows the pouch and the plate following the pointer,
the bands' stretch and strain, the arc of dots, the release and the ghost of the last pull.

``--clip calibrate --stages 3,4``: a short clip in place of the tour. On each stage, with the kit of
its ``tests`` row: a full pull by a mouse drag (too hard: a knock-out or a pop, and the card says
so), Again, then the calibrated pull of the stage's clear launch (the clear). Each pair must give a
fail and then a clear.

Usage:
    python tests/e2e/range_record.py [--port 8792] [--out tests/e2e/out/range_record] [--clip calibrate --stages 3,4 | --clip pulls]
        [--size 1920x1080]
Needs ffmpeg on the PATH. Writes range_record.mp4 and a timeline (timeline.json) in --out.
"""
from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

E2E_DIR = Path(__file__).resolve().parent
REPO_ROOT = E2E_DIR.parent.parent
sys.path.insert(0, str(REPO_ROOT))

from server import range_levels as rl  # noqa: E402

SIZE = [1280, 720]  # the window (--size)
MAX_STARTS_PER_S = 6  # the sound budget of the sound engine (client/src/audio.js SOUND_BUDGET)


def sound_report(log: list[dict[str, Any]], t0: float, length: float) -> dict[str, Any]:
    """Starts in each second from ``t0`` (the audio clock), the most in any 1 s window, by kind."""
    ts = sorted(float(e["t"]) - t0 for e in log if 0.0 <= float(e["t"]) - t0 <= length)
    kinds: dict[str, int] = {}
    for e in log:
        if 0.0 <= float(e["t"]) - t0 <= length:
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    bins = [0] * (int(length) + 1)
    for t in ts:
        bins[min(len(bins) - 1, int(t))] += 1
    most = 0
    j = 0
    for i, t in enumerate(ts):
        while ts[j] <= t - 1.0:
            j += 1
        most = max(most, i - j + 1)
    return {"total": len(ts), "per_second": bins, "most_in_any_1s": most, "by_kind": dict(sorted(kinds.items()))}


class Player:
    def __init__(self, page: Any, t0: float) -> None:
        self.pg = page
        self.t0 = t0
        self.timeline: list[dict[str, Any]] = []

    def mark(self, what: str) -> None:
        self.timeline.append({"t": round(time.time() - self.t0, 2), "what": what})

    def st(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.getState()")

    def cmd(self, c: dict[str, Any]) -> None:
        self.pg.evaluate("(c) => window.__squishy.sendCommand(c)", c)

    def wait(self, pred: Any, timeout: float) -> dict[str, Any]:
        t0 = time.monotonic()
        while True:
            s = self.st()
            if pred(s) or time.monotonic() - t0 > timeout:
                return s
            time.sleep(0.05)

    def ready(self, look: float = 1.4) -> None:
        """Boop at the launcher; the intro plays out; a short look as a player would take."""
        self.wait(lambda s: s["phase"] == "room" and s["intro"] == "done", 15)
        time.sleep(look)

    def drag(self, pull: float, angle_deg: float, style: str = "back", steps: int = 24, hold_s: float = 0.35) -> None:
        """A real mouse drag from Boop: ``back`` against the aim (a sling), ``point`` along it; release.

        The pouch or the plate follows the pointer 1 to 1: a drag of the launcher's stroke on the
        screen (``screenPoints().fullPx``) is a full pull."""
        import math

        pts = self.pg.evaluate("() => window.__squishyRange.screenPoints()")
        x, y = pts["boop"]["x"], pts["boop"]["y"]
        full = float(pts.get("fullPx") or 0.22 * SIZE[0])
        sg = -1.0 if style == "back" else 1.0
        dx = sg * pull * full * math.cos(math.radians(angle_deg))
        dy = -sg * pull * full * math.sin(math.radians(angle_deg))  # the screen's y runs down
        self.pg.mouse.move(x, y)
        self.pg.mouse.down()
        for k in range(1, steps + 1):
            self.pg.mouse.move(x + dx * k / steps, y + dy * k / steps)
            time.sleep(0.03)
        time.sleep(hold_s)
        self.pg.mouse.up()

    def run(self, what: str, pull: float, angle: float, by_drag: bool = False, style: str = "back", slow: bool = False) -> dict[str, Any]:
        self.mark(f"launch: {what}")
        if by_drag:
            self.drag(pull, angle, style, steps=40 if slow else 24, hold_s=0.8 if slow else 0.35)
        else:
            self.pg.evaluate("([p, a]) => window.__squishyRange.launch(p, a)", [pull, angle])
        self.wait(lambda s: s["phase"] == "flight", 5)
        s = self.wait(lambda s: s["phase"] == "tally" and s["card"], 30)
        r = (s.get("lastRun") or {}).get("result")
        self.mark(f"card: {r} {(s.get('card') or {}).get('line', '')}")
        time.sleep(1.6)  # a player reads the card
        return s

    def buy_first(self) -> None:
        """The card's Shop offer, the first buy that the wallet pays for, then Escape (the card stays)."""
        offer = self.pg.locator("#btn-range-shop-offer")
        if not (offer.count() and offer.is_visible()):
            return
        offer.click()
        time.sleep(0.8)
        m = (self.st().get("shop") or {}).get("model") or {}
        pick = next((o for o in m.get("offers") or [] if o.get("ok")), None)
        if pick is not None:
            self.mark(f"buy: {pick['label']}")
            self.pg.locator(f"#shop-buy-{pick['key']}").click()
            time.sleep(0.8)
        self.pg.keyboard.press("Escape")
        time.sleep(0.4)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8792)
    ap.add_argument("--out", default=str(E2E_DIR / "out" / "range_record"))
    ap.add_argument("--clip", default="", choices=("", "calibrate", "pulls"))
    ap.add_argument("--stages", default="3,4", help="1-based stages of the calibrate clip")
    ap.add_argument("--size", default="1280x720", help="the window, WIDTHxHEIGHT")
    args = ap.parse_args()
    SIZE[:] = [int(v) for v in args.size.lower().split("x")]
    clip_ok = True
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    vid_dir = out / "video"
    if vid_dir.exists():
        shutil.rmtree(vid_dir)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ffmpeg is not on the PATH")
        return 1

    from playwright.sync_api import sync_playwright

    log = open(out / "server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "server", "--port", str(args.port), "--no-pid-file", "--no-cmdlog"],
        cwd=str(REPO_ROOT),
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    errs: list[str] = []
    try:
        base = f"http://127.0.0.1:{args.port}/"
        deadline = time.monotonic() + 30
        while True:
            try:
                with urllib.request.urlopen(base + "healthz", timeout=1) as r:
                    if r.status == 200:
                        break
            except Exception:
                if time.monotonic() > deadline:
                    raise RuntimeError("the server did not start") from None
                time.sleep(0.2)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
            ctx = browser.new_context(
                viewport={"width": SIZE[0], "height": SIZE[1]},
                record_video_dir=str(vid_dir),
                record_video_size={"width": SIZE[0], "height": SIZE[1]},
            )
            video_t0 = time.time()
            pg = ctx.new_page()
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
            pg.goto(base, wait_until="domcontentloaded")
            pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=30000)
            pg.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=10000)
            time.sleep(0.6)
            # A click starts the sound (the browser's rule): on the title, where it touches nothing
            pg.mouse.click(40, 22)
            time.sleep(0.5)
            audio_t0_ms = pg.evaluate("() => window.__squishyRange.startAudioRecording()")
            P = Player(pg, time.time())
            sound_t0 = float(pg.evaluate("() => window.__squishyRange.soundStarts().now") or 0.0)
            start = time.time()
            P.mark("the Range")
            pg.click("#btn-range")
            if not audio_t0_ms:
                time.sleep(0.3)
                audio_t0_ms = pg.evaluate("() => window.__squishyRange.startAudioRecording()")

            if args.clip == "calibrate":
                clip_ok = play_calibrate(P, pg, [int(x) - 1 for x in args.stages.split(",") if x.strip()])
            elif args.clip == "pulls":
                clip_ok = play_pulls(P, pg)
            else:
                play_tour(P, pg)
            time.sleep(1.0)
            end = time.time()
            starts = pg.evaluate("() => window.__squishyRange.soundStarts()")
            b64 = pg.evaluate("() => window.__squishyRange.stopAudioRecording()")
            ctx.close()  # writes the video
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        log.close()
    return finish(out, vid_dir, ffmpeg, start, end, video_t0, audio_t0_ms, b64, starts, sound_t0, errs, P, args.clip, clip_ok)


ZERO_KIT = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0}


def play_calibrate(P: Player, pg: Any, stages: list[int]) -> bool:
    """On each stage: a full pull (too hard), Again, the calibrated pull (the clear).

    The first stage starts from a saved wallet (``range_restore``, once per server session) that owns
    the stage's test kit and has cleared the stages before it: the card's buys and its advice then
    match the gear that Boop wears. A later stage of the list gets its kit by the test hook.
    """
    from server import range_wallet as rwal

    ok = True
    for n, idx in enumerate(stages):
        t = rl.LEVELS[idx]["tests"]
        launcher, band_ang, _hold = t["band"]
        _cl, cpull, cang, _ch = t["clear"]
        if n == 0:
            blob = {
                "format": rwal.WALLET_FORMAT,
                "version": rwal.WALLET_VERSION,
                "cents": 0,
                "earned_cents": 0,
                "spent_cents": 0,
                "progress": {"kit": {k: v for k, v in t["kit"].items() if v > 0}, "cleared": {rl.LEVELS[j]["key"]: 1 for j in range(idx)}, "runs": 0},
            }
            P.cmd({"cmd": "range_restore", "best": {}, "best_goal": {}, "wallet": blob})
        else:
            P.cmd({"cmd": "range_kit", **ZERO_KIT, **t["kit"], "open": 6})
        time.sleep(0.3)
        P.cmd({"cmd": "range_level", "level": idx, "launcher": launcher})
        P.ready()
        P.pg.keyboard.press("Digit2" if launcher == "cannon" else "Digit1")
        time.sleep(0.4)
        # A drag past the full length: the pull stops at 1 (aimFromDrag)
        s = P.run(f"stage {idx + 1}, a full pull", 1.1, band_ang, by_drag=True)
        hard = (s.get("lastRun") or {}).get("result")
        pg.click("#btn-range-again")
        P.ready(1.0)
        s = P.run(f"stage {idx + 1}, a calibrated pull", cpull, cang, by_drag=True)
        clear = (s.get("lastRun") or {}).get("result")
        good = hard in ("ko", "pop") and clear == "clear"
        P.mark(f"stage {idx + 1}: full pull {hard}, calibrated pull {clear} {'ok' if good else 'FAIL'}")
        ok = ok and good
    return ok


def play_pulls(P: Player, pg: Any) -> bool:
    """A light, a middle and a full pull on each launcher, by slow real drags (the module's docstring)."""
    ok = True
    for idx, launcher, ang in ((1, "sling", 55.0), (3, "cannon", 14.0)):
        t = rl.LEVELS[idx]["tests"]
        P.cmd({"cmd": "range_kit", **ZERO_KIT, **t["kit"], "open": 6})
        time.sleep(0.3)
        P.cmd({"cmd": "range_level", "level": idx, "launcher": launcher})
        P.ready()
        P.pg.keyboard.press("Digit2" if launcher == "cannon" else "Digit1")
        time.sleep(0.4)
        for what, pull, style in (("a light pull, back", 0.35, "back"), ("a middle pull, pointed", 0.65, "point"), ("a full pull, back", 1.0, "back")):
            s = P.run(f"stage {idx + 1}, {launcher}: {what}", pull, ang, by_drag=True, style=style, slow=True)
            lr = (s.get("lastRun") or {}).get("launch") or {}
            sent = float(lr.get("angle_deg", -999))
            good = abs(sent - ang) <= 1.0 and abs(float(lr.get("pull", -1)) - pull) <= 0.03
            P.mark(f"sent {sent:.1f} deg, pull {float(lr.get('pull', -1)):.2f}: {'ok' if good else 'FAIL'}")
            ok = ok and good
            pg.click("#btn-range-again")
            P.ready(0.8)
    return ok


def play_tour(P: Player, pg: Any) -> None:
    """Stages 1, 2, 3 and 6 as a new player would (the module's docstring)."""
    # Stage 1: a soft try by drag, Again, the clear, a buy, Next
    P.ready()
    P.run("stage 1, too soft", 0.5, 22.0, by_drag=True)
    pg.click("#btn-range-again")
    P.ready(1.0)
    _l, pull, ang, _h = rl.LEVELS[0]["tests"]["clear"]
    P.run("stage 1, the clear", pull, ang, by_drag=True)
    P.buy_first()
    pg.click("#btn-range-next")

    # Stage 2: too hard with no helmet first (the test kit: a knock-out), then the clear
    P.ready()
    t = rl.LEVELS[1]["tests"]
    _hl, hpull, hang, _hh, change = t["hard"]
    P.cmd({"cmd": "range_kit", **ZERO_KIT, **t["kit"], **change, "open": 6})
    time.sleep(0.3)
    P.run("stage 2, too hard with no helmet", hpull, hang)
    P.cmd({"cmd": "range_kit", **ZERO_KIT, **t["kit"], "open": 6})
    time.sleep(0.3)
    pg.click("#btn-range-again")
    P.ready(1.0)
    _l, pull, ang, _h = t["clear"]
    P.run("stage 2, the clear", pull, ang)
    pg.click("#btn-range-next")

    # Stage 3: the Cannon by key 2, the bell
    P.ready()
    pg.keyboard.press("Digit2")
    time.sleep(0.5)
    t = rl.LEVELS[2]["tests"]
    P.cmd({"cmd": "range_kit", **ZERO_KIT, **t["kit"], "open": 6})
    time.sleep(0.3)
    _l, pull, ang, _h = t["clear"]
    P.run("stage 3, the bell", pull, ang)
    hl, hpull, hang, _hh, change = t["hard"]
    P.cmd({"cmd": "range_kit", **ZERO_KIT, **t["kit"], **change, "open": 6})
    time.sleep(0.3)
    pg.click("#btn-range-again")
    P.ready(1.0)
    P.run("stage 3, too hard (a knock-out in the launcher)", hpull, hang)

    # Stage 6 with its proof kit
    t = rl.LEVELS[5]["tests"]
    P.cmd({"cmd": "range_kit", **ZERO_KIT, **t["kit"], "open": 6})
    time.sleep(0.3)
    cl, cpull, cang, _ch = t["clear"]
    P.cmd({"cmd": "range_level", "level": 5, "launcher": cl})
    P.ready()
    _wl, wpull, wang, _wh = t["weak"]
    P.run("stage 6, too soft", wpull, wang)
    pg.click("#btn-range-again")
    P.ready(1.0)
    P.run("stage 6, the Big Wall", cpull, cang)


def finish(out: Path, vid_dir: Path, ffmpeg: str, start: float, end: float, video_t0: float, audio_t0_ms: Any,
           b64: Any, starts: dict[str, Any], sound_t0: float, errs: list[str], P: Player, clip: str, clip_ok: bool) -> int:
    """Join the picture and the sound, write the timeline, print the report."""
    vids = sorted(vid_dir.glob("*.webm"))
    if not vids:
        print("no video was written")
        return 1
    audio = out / "sound.webm"
    if b64:
        audio.write_bytes(base64.b64decode(b64))
    cut0 = max(0.0, start - video_t0)
    length = end - start
    audio_off = (audio_t0_ms / 1000.0 - video_t0) if audio_t0_ms else 0.0
    mp4 = out / "range_record.mp4"
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(vids[0])]
    if b64:
        cmd += ["-itsoffset", f"{audio_off:.3f}", "-i", str(audio)]
    cmd += ["-ss", f"{cut0:.3f}", "-t", f"{length:.3f}", "-map", "0:v:0"]
    if b64:
        cmd += ["-map", "1:a:0", "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-r", "30", str(mp4)]
    subprocess.run(cmd, check=True)
    snd = sound_report(starts.get("log") or [], sound_t0, length)
    timeline = {"length_s": round(length, 2), "sound": bool(b64), "console_errors": errs, "sound_starts": snd, "events": P.timeline}
    (out / "timeline.json").write_text(json.dumps(timeline, indent=1), encoding="utf-8")
    print(f"recording: {mp4} ({length:.1f} s, sound {'yes' if b64 else 'no'}, console errors {len(errs)})")
    for e in P.timeline:
        print(f"  {e['t']:6.2f} s  {e['what']}")
    print(f"sound starts: {snd['total']} in {length:.0f} s; most in any 1 s: {snd['most_in_any_1s']} "
          f"(budget {MAX_STARTS_PER_S}); by kind {snd['by_kind']}")
    print("  per second: " + " ".join(str(n) for n in snd["per_second"]))
    sound_ok = snd["most_in_any_1s"] <= MAX_STARTS_PER_S
    if clip:
        return 0 if clip_ok and b64 and not errs and sound_ok else 1
    return 0 if 60.0 <= length <= 90.0 and b64 and not errs and sound_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
