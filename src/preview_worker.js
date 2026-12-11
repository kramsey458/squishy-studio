/**
 * Web preview server worker (module worker).
 *
 * Loads Pyodide (CPython + numpy in WebAssembly) from the jsDelivr CDN at one
 * pinned version, writes the project's server/ sources and Boop's mesh into
 * its in-memory file system, and runs server/web_entry.py: the real
 * ServerCore, protocol v1 codec and ToyBackend. The page talks to it through
 * LocalHub / LocalSocket (local_socket.js). The message format is described
 * there.
 *
 * Adaptive real-time pacing: starts at nominal 60 Hz / 5 substeps. When a
 * slow device (phone or throttled CPU) cannot hold 60 Hz, steps down tick rate
 * and substep count while passing actual elapsed wall_dt so Boop moves at
 * real-time (1.0x) speed rather than slow motion. Backgrounding pauses ticks
 * cleanly so returning never causes a catch-up burst.
 */

export const PYODIDE_VERSION = "314.0.8";
const PYODIDE_BASE = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;

// Uncompressed bytes that Pyodide fetches for this version: pyodide.asm.mjs,
// pyodide.asm.wasm, python_stdlib.zip, pyodide-lock.json and the numpy wheel.
// Used only to draw the loading bar; the bar never passes LOAD_SHARE before
// the Python side reports its own progress.
const RUNTIME_BYTES = 16_473_346;
const LOAD_SHARE = 0.85;

// Bundle layout written by scripts/build_preview.py, relative to this file.
const MANIFEST_URL = new URL("../py/manifest.json", import.meta.url);
const PY_ROOT_URL = new URL("../py/", import.meta.url);
const FS_ROOT = "/app";

// The compiled soft-body core (softcore/, built by scripts/build_softcore.py): the hot loops of the
// soft-body step in WebAssembly. It works in place on NumPy's arrays in Pyodide's own memory.
// server/soft_core.py uses it when "softcore_js" is registered and keeps the NumPy path when not.
const SOFTCORE_URL = new URL("./softcore.wasm", import.meta.url);
const SOFTCORE_STACK = 1 << 18;
// The wrecking courses' block solver (wreckcore/, built by scripts/build_wreckcore.py), loaded the
// same way as "wreckcore_js" for server/wreck_core.py. Without it the blocks stand still.
const WRECKCORE_URL = new URL("./wreckcore.wasm", import.meta.url);
let softCoreOn = false;

let pyodide = null;
let session = null;
let tickHz = 60;
let booted = false;
let fatal = null;

/** Live socket generation (0 = none) and connects that wait for boot. */
let liveGen = 0;
let pendingGen = 0;

/**
 * The room that the page picked from the free space of the screen
 * (client/src/camera_fit.js pickRoom): {width, height} in m, or null for the
 * default room. The first message counts: the room is fixed for the session.
 * A connect without a room message before it means the default room.
 */
let roomPick;
let roomKnown = null;
const roomReady = new Promise((resolve) => {
  roomKnown = resolve;
});
function setRoom(room) {
  if (roomPick !== undefined) return;
  const ok = room && Number.isFinite(room.width) && Number.isFinite(room.height);
  roomPick = ok ? { width: Number(room.width), height: Number(room.height) } : null;
  roomKnown();
}

// ---------------------------------------------------------------------------
// Loading progress: count body bytes of every fetch while the runtime loads
// ---------------------------------------------------------------------------

let expectedBytes = RUNTIME_BYTES;
let receivedBytes = 0;
let stageDetail = "Downloading the Python runtime (first visit only, about 16 MB)";
let lastProgressPost = 0;

function postProgress(force = false) {
  const now = performance.now();
  if (!force && now - lastProgressPost < 100) return;
  lastProgressPost = now;
  const fraction = Math.min(LOAD_SHARE - 0.01, (receivedBytes / expectedBytes) * LOAD_SHARE);
  self.postMessage({ t: "progress", fraction, detail: stageDetail });
}

const nativeFetch = self.fetch.bind(self);
let countingFetch = true;
self.fetch = async (input, init) => {
  const resp = await nativeFetch(input, init);
  if (!countingFetch || !resp.body || !resp.ok) return resp;
  const reader = resp.body.getReader();
  const counted = new ReadableStream({
    async pull(ctrl) {
      const { done, value } = await reader.read();
      if (done) {
        ctrl.close();
        return;
      }
      receivedBytes += value.byteLength;
      postProgress();
      ctrl.enqueue(value);
    },
    cancel(reason) {
      return reader.cancel(reason);
    },
  });
  return new Response(counted, {
    status: resp.status,
    statusText: resp.statusText,
    headers: resp.headers,
  });
};

// ---------------------------------------------------------------------------
// Frame helpers: Python returns [u32 LE length][frame] records in one buffer
// ---------------------------------------------------------------------------

function pyBytesToU8(pyBytes) {
  const u8 = pyBytes.toJs();
  if (typeof pyBytes.destroy === "function") pyBytes.destroy();
  return u8;
}

function splitFrames(u8) {
  const bufs = [];
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  let off = 0;
  while (off + 4 <= u8.byteLength) {
    const len = dv.getUint32(off, true);
    off += 4;
    bufs.push(u8.buffer.slice(u8.byteOffset + off, u8.byteOffset + off + len));
    off += len;
  }
  return bufs;
}

function postFrames(gen, bufs) {
  if (bufs.length === 0 || gen !== liveGen) return;
  self.postMessage({ t: "frames", gen, bufs }, bufs);
}

function postPacked(gen, pyBytes) {
  postFrames(gen, splitFrames(pyBytesToU8(pyBytes)));
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------

async function fetchBytes(url, attempts = 3) {
  for (let i = 1; ; i++) {
    try {
      const resp = await self.fetch(url);
      if (!resp.ok) throw new Error(`HTTP ${resp.status} for ${url}`);
      return new Uint8Array(await resp.arrayBuffer());
    } catch (err) {
      if (i >= attempts) throw new Error(`could not load ${url}: ${err && err.message ? err.message : err}`);
      await new Promise((r) => setTimeout(r, 300 * i));
    }
  }
}

/** Map `fn` over `items` with at most `limit` calls in flight; the results keep the order of `items`. */
async function mapLimit(items, limit, fn) {
  const out = new Array(items.length);
  let next = 0;
  const lane = async () => {
    while (next < items.length) {
      const i = next++;
      out[i] = await fn(items[i]);
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, lane));
  return out;
}

/**
 * The manifest and the server's files, fetched beside the runtime's download. One file at a time
 * after the runtime cost about 0.25 s a file on GitHub Pages (5.6 s for 22 small files, 0.4 MB, on a
 * cold visit): now they come during the runtime's download and start.
 */
async function fetchServerFiles() {
  const manifestResp = await nativeFetch(MANIFEST_URL);
  if (!manifestResp.ok) throw new Error(`HTTP ${manifestResp.status} for py/manifest.json`);
  const manifest = await manifestResp.json();
  expectedBytes = RUNTIME_BYTES + manifest.files.reduce((a, f) => a + f.size, 0);
  const datas = await mapLimit(manifest.files, 8, (f) => fetchBytes(new URL(f.path, PY_ROOT_URL)));
  return { manifest, datas };
}

/** Compile the soft-body core. Null when it does not load: the step then uses NumPy only. */
async function compileSoftCore(url = SOFTCORE_URL) {
  try {
    const resp = await nativeFetch(url);
    if (!resp.ok) throw new Error(`HTTP ${resp.status} for ${url.pathname}`);
    return await WebAssembly.compile(await resp.arrayBuffer());
  } catch (e) {
    console.warn("soft-body core not loaded, NumPy path:", e);
    return null;
  }
}

/** Give the core Pyodide's memory and a stack of its own, and register it for server/soft_core.py. */
async function attachSoftCore(compiled, jsName = "softcore_js") {
  const module = await compiled;
  if (!module) return;
  try {
    const instance = await WebAssembly.instantiate(module, { env: { memory: pyodide._module.memory } });
    const stack = pyodide._module._malloc(SOFTCORE_STACK);
    if (!stack) throw new Error("no memory for the core's stack");
    instance.exports.__stack_pointer.value = (stack + SOFTCORE_STACK) & ~15;
    pyodide.registerJsModule(jsName, instance.exports);
    if (jsName === "softcore_js") softCoreOn = true;
  } catch (e) {
    console.warn("soft-body core not loaded, NumPy path:", e);
  }
}

async function boot() {
  postProgress(true);
  const serverFiles = fetchServerFiles();
  serverFiles.catch(() => {}); // a failure is thrown below, where boot waits for the files
  const softCore = compileSoftCore();
  const wreckCore = compileSoftCore(WRECKCORE_URL);

  const mod = await import(`${PYODIDE_BASE}pyodide.mjs`);
  pyodide = await mod.loadPyodide({ indexURL: PYODIDE_BASE, stdout: () => {}, stderr: (s) => console.warn(s) });
  stageDetail = "Loading numpy";
  postProgress(true);
  await pyodide.loadPackage("numpy", { messageCallback: () => {}, errorCallback: (s) => console.warn(s) });

  stageDetail = "Loading Boop's mesh and the server code";
  postProgress(true);
  const { manifest, datas } = await serverFiles;
  manifest.files.forEach((f, i) => {
    const full = `${FS_ROOT}/${f.path}`;
    pyodide.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
    pyodide.FS.writeFile(full, datas[i]);
  });
  countingFetch = false;

  // Import server/web_entry.py without server/__init__.py: that file imports
  // the socket runtime (asyncio, threads, sockets), which the preview never uses.
  pyodide.runPython(`
import sys, types
if "${FS_ROOT}" not in sys.path:
    sys.path.insert(0, "${FS_ROOT}")
_pkg = types.ModuleType("server")
_pkg.__path__ = ["${FS_ROOT}/server"]
sys.modules["server"] = _pkg
del _pkg
`);
  await attachSoftCore(softCore);
  await attachSoftCore(wreckCore, "wreckcore_js");
  const webEntry = pyodide.pyimport("server.web_entry");
  await roomReady;
  session = webEntry.WebSession.callKwargs(FS_ROOT, {
    seed: 1,
    position_encoding: "f32",
    build: manifest.build || "web-preview",
    load_offset: LOAD_SHARE,
    ...(roomPick ? { room_width: roomPick.width, room_height: roomPick.height } : {}),
  });
  webEntry.destroy();
  tickHz = session.caps.tick_hz;
  booted = true;

  if (pendingGen) {
    const gen = pendingGen;
    pendingGen = 0;
    openSocket(gen);
  }

  // Load the backend. STATUS frames go out one by one while it loads.
  const emit = (frame) => {
    if (!liveGen) return;
    const u8 = frame.toJs();
    frame.destroy?.();
    postFrames(liveGen, [u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength)]);
  };
  const held = session.initialize(emit);
  held.destroy?.();
  if (session.can_tick()) startTicking();
}

function openSocket(gen) {
  liveGen = gen;
  self.postMessage({ t: "open", gen });
  postPacked(gen, session.connect_packed());
  if (session.can_tick()) startTicking();
}

// ---------------------------------------------------------------------------
// Tick loop (adaptive real-time pacing + clean background pause/resume)
// ---------------------------------------------------------------------------

// Quality tiers chosen dynamically from measured worker tick cost so slow
// phones keep real-time speed AND leave CPU headroom for rendering & touch.
const ADAPT_TIERS = [
  { hz: 60, maxSubsteps: 5 }, // Tier 0: fast desktop/mobile GPU+CPU
  { hz: 45, maxSubsteps: 3 }, // Tier 1: moderate load
  { hz: 30, maxSubsteps: 2 }, // Tier 2: slow CPU / heavy throttle
];

// a setTimeout id, YIELD while a yield to the event loop is on its way, or SPIN while yields wait
// for the due time (the coarse clock, below)
let tickTimer = null;
const YIELD = "yield";
const SPIN = "spin";
let nextDeadline = 0;
let lastTickStartMs = 0;
let pageHidden = false;
let adaptTier = 0;
let ewmaCostMs = 5.0;
let overBudgetStreak = 0;
let underBudgetStreak = 0;
// Optional test-only slowdown factor (1 = real speed; >1 burns extra CPU inside worker
// because Chromium CDP Emulation.setCPUThrottlingRate does not throttle dedicated workers).
let testSlowdownRate = 1;

const perf = {
  ticks: 0,
  costSum: 0,
  costs: [],
  pySum: 0,
  substepsSum: 0,
  windowStart: 0,
  simTimeStart: 0,
};

function currentTier() {
  return ADAPT_TIERS[adaptTier] || ADAPT_TIERS[0];
}

function updateAdaptTier(costMs) {
  ewmaCostMs = ewmaCostMs * 0.8 + costMs * 0.2;
  const tier = currentTier();
  const targetPeriod = 1000 / tier.hz;
  // Step down promptly if tick cost leaves little headroom (< 25%) for main thread
  if (ewmaCostMs > targetPeriod * 0.72 || costMs > targetPeriod * 1.15) {
    overBudgetStreak += 1;
    underBudgetStreak = 0;
    if (overBudgetStreak >= 5 && adaptTier < ADAPT_TIERS.length - 1) {
      adaptTier += 1;
      overBudgetStreak = 0;
    }
  } else if (adaptTier > 0) {
    overBudgetStreak = 0;
    // Recover only when comfortably below the faster tier's budget
    const faster = ADAPT_TIERS[adaptTier - 1];
    const fasterPeriod = 1000 / faster.hz;
    const estFasterCost = ewmaCostMs * (faster.maxSubsteps / Math.max(1, tier.maxSubsteps));
    if (estFasterCost < fasterPeriod * 0.55) {
      underBudgetStreak += 1;
      if (underBudgetStreak >= 45) {
        adaptTier -= 1;
        underBudgetStreak = 0;
      }
    } else {
      underBudgetStreak = 0;
    }
  } else {
    overBudgetStreak = 0;
  }
}

function resetPerfWindow(now) {
  perf.costs.length = 0;
  perf.costSum = 0;
  perf.pySum = 0;
  perf.substepsSum = 0;
  perf.windowStart = now;
  perf.simTimeStart = session ? Number(session.sim_time) : 0;
}

// A tick that is due or late runs after a yield to the event loop (the page's messages that wait
// run first), not after a timer: a nested timer waits at least 4 ms, and that held each late tick
// 4 ms or more (a long flight on a Windows PC: 51 to 53 ticks a second with the timer, 55 with the yield).
const yieldChannel = new MessageChannel();
yieldChannel.port1.onmessage = () => {
  if (tickTimer === SPIN) {
    if (performance.now() < tickDueMs) {
      yieldChannel.port2.postMessage(0);
      return;
    }
  } else if (tickTimer !== YIELD) {
    return;
  }
  tickTimer = null;
  tickOnce();
};

// The coarse clock. On Windows, Chrome's renderer can lose the 1 ms timer: its timers then run
// on the default clock of about 15.6 ms. A tick's timer then wakes up to 15.6 ms late, the
// catch-up tick runs at once after it, and two snapshots reach the page together. The page draws
// one tick behind the newest snapshot, so it holds Boop still until the pair arrives (20 to 30 %
// of the frames of a throw or a flight, on any build).
//
// The repair: the page sends a beat on each animation frame (preview_boot.js). The screen's
// refresh drives a beat, not a timer. A beat at or after a tick's due time starts that tick at
// once. When the timer is late twice (the coarse clock), the last beat before a due time yields
// to the event loop until that time (SPIN: one frame at most, only while the clock is coarse), so
// each tick starts on time. A short probe timer every 2 s finds when the 1 ms timer is back. With
// the 1 ms timer the timer starts each tick on time and a beat finds nothing due.
const LATE_MS = 2; // a tick's timer later than this is on the coarse clock
let tickDueMs = 0;
let coarseClock = false;
let lateTimers = 0;
let beatGapMs = 16.7;
let lastBeatMs = 0;
let probeTimer = null;
let preciseProbes = 0;

function noteTimerLate(late) {
  if (!late) {
    lateTimers = 0;
    return;
  }
  lateTimers += 1;
  if (lateTimers >= 2 && !coarseClock) {
    coarseClock = true;
    preciseProbes = 0;
    if (probeTimer === null) probeTimer = setTimeout(probeClock, 2000);
  }
}

/** Three 5 ms timers on time in a row: the 1 ms timer is back. */
function probeClock() {
  probeTimer = null;
  if (!coarseClock) return;
  const wantMs = performance.now() + 5;
  probeTimer = setTimeout(() => {
    probeTimer = null;
    preciseProbes = performance.now() - wantMs < 1 ? preciseProbes + 1 : 0;
    if (preciseProbes >= 3) {
      coarseClock = false;
      lateTimers = 0;
      preciseProbes = 0;
    } else {
      probeTimer = setTimeout(probeClock, preciseProbes > 0 ? 50 : 2000);
    }
  }, 5);
}

function timerTick() {
  noteTimerLate(performance.now() - tickDueMs > LATE_MS);
  tickOnce();
}

function onBeat() {
  const now = performance.now();
  if (lastBeatMs > 0) {
    const gap = now - lastBeatMs;
    if (gap > 2 && gap < 40) beatGapMs += (gap - beatGapMs) * 0.1;
  }
  lastBeatMs = now;
  if (tickTimer === null || tickTimer === YIELD || tickTimer === SPIN) return;
  if (now >= tickDueMs) {
    // the timer has not started a due tick
    if (now - tickDueMs > LATE_MS) noteTimerLate(true);
    clearTimeout(tickTimer);
    tickTimer = null;
    tickOnce();
  } else if (coarseClock && tickDueMs - now < beatGapMs) {
    // the next beat comes after the due time
    clearTimeout(tickTimer);
    tickTimer = SPIN;
    yieldChannel.port2.postMessage(0);
  }
}

function scheduleTick(delayMs) {
  if (delayMs >= 1) {
    tickDueMs = performance.now() + delayMs;
    tickTimer = setTimeout(timerTick, delayMs);
  } else {
    tickTimer = YIELD;
    yieldChannel.port2.postMessage(0);
  }
}

function startTicking() {
  if (tickTimer !== null || pageHidden) return;
  const now = performance.now();
  nextDeadline = now;
  lastTickStartMs = 0;
  resetPerfWindow(now);
  scheduleTick(0);
}

function stopTicking() {
  if (tickTimer !== null && tickTimer !== YIELD && tickTimer !== SPIN) clearTimeout(tickTimer);
  tickTimer = null;
  lastTickStartMs = 0;
}

function reportPerf(now) {
  const n = perf.costs.length;
  if (n === 0) return;
  const sorted = perf.costs.slice().sort((a, b) => a - b);
  const seconds = Math.max(0.001, (now - perf.windowStart) / 1000);
  const simNow = session ? Number(session.sim_time) : perf.simTimeStart;
  const simDelta = Math.max(0, simNow - perf.simTimeStart);
  const rangeOn = Boolean(session && session.range_active);
  const tier = currentTier();
  const effectiveHz = rangeOn
    ? Math.min(tickHz, Math.round(1000 / Math.max(1000 / tickHz, ewmaCostMs)))
    : tier.hz;
  self.postMessage({
    t: "perf",
    tick_hz: tickHz,
    effective_tick_hz: effectiveHz,
    adapt_tier: adaptTier,
    ticks_per_s: n / seconds,
    realtime_ratio: simDelta / seconds,
    sim_time: simNow,
    substeps_mean: perf.substepsSum / n,
    tick_ms_mean: perf.costSum / n,
    tick_ms_p50: sorted[Math.floor(n * 0.5)],
    tick_ms_p95: sorted[Math.min(n - 1, Math.floor(n * 0.95))],
    py_tick_ms_mean: perf.pySum / n,
    total_ticks: perf.ticks,
    soft_core: softCoreOn,
  });
  resetPerfWindow(now);
}

function tickOnce() {
  tickTimer = null;
  if (pageHidden || !liveGen || !session || !session.can_tick()) return;
  const t0 = performance.now();
  const rangeOn = Boolean(session.range_active);
  const tier = rangeOn ? ADAPT_TIERS[0] : currentTier();
  const nominalDt = 1 / tier.hz;
  const wallDt =
    lastTickStartMs > 0
      ? Math.min(0.1, Math.max(0.004, (t0 - lastTickStartMs) / 1000))
      : nominalDt;
  lastTickStartMs = t0;

  let packed;
  try {
    // In Range, omit wall_dt/max_substeps (undefined -> Python None, never JS null/JsNull)
    // so every machine runs the exact same fixed 1/60 s step.
    packed = rangeOn
      ? session.tick_packed(undefined, undefined)
      : session.tick_packed(wallDt, tier.maxSubsteps);
  } catch (err) {
    console.error("[preview worker] tick failed:", err);
    return;
  }
  postPacked(liveGen, packed);
  if (testSlowdownRate > 1) {
    const pyMs = Math.max(0.5, session.last_tick_ms || performance.now() - t0);
    const burnEnd = performance.now() + pyMs * (testSlowdownRate - 1);
    while (performance.now() < burnEnd) {
      // Simulate slow phone CPU inside worker for headless proof tests
    }
  }
  const t1 = performance.now();
  const cost = t1 - t0;
  updateAdaptTier(cost);

  perf.ticks += 1;
  perf.costSum += cost;
  perf.costs.push(cost);
  perf.pySum += session.last_tick_ms;
  perf.substepsSum += session.last_substeps || 0;
  if (t1 - perf.windowStart >= 1000) reportPerf(t1);

  const nextPeriod = 1000 / (rangeOn ? tickHz : currentTier().hz);
  nextDeadline += nextPeriod;
  // Allow up to 2 ticks of smooth catch-up after an occasional launch/impact spike so the
  // Range holds a steady 60.0 ticks/s instead of permanently slipping behind wall time.
  if (t1 - nextDeadline > nextPeriod * 2) nextDeadline = t1;
  scheduleTick(nextDeadline - performance.now());
}

// ---------------------------------------------------------------------------
// Page messages
// ---------------------------------------------------------------------------

function closeLive(reason) {
  if (!liveGen) return;
  liveGen = 0;
  stopTicking();
  if (session) session.disconnect(reason);
}

self.addEventListener("message", (ev) => {
  const msg = ev.data;
  if (!msg || typeof msg !== "object") return;
  if (msg.t === "beat") {
    onBeat();
  } else if (msg.t === "room") {
    setRoom(msg);
  } else if (msg.t === "connect") {
    setRoom(null); // no effect if the page sent its room first
    if (fatal) return; // stays CONNECTING; the page shows the error
    if (liveGen) {
      // A newer socket replaces the old one (the page closed it first).
      const old = liveGen;
      closeLive("replaced");
      self.postMessage({ t: "close", gen: old, code: 4001, reason: "Replaced by newer connection" });
    }
    if (booted) openSocket(msg.gen);
    else pendingGen = msg.gen;
  } else if (msg.t === "send") {
    if (msg.gen !== liveGen || !session) return;
    const result = session.receive_packed(new Uint8Array(msg.buf));
    const [packed, code] = result.toJs();
    result.destroy?.();
    if (packed.byteLength > 0) postFrames(liveGen, splitFrames(packed));
    if (code) {
      const gen = liveGen;
      closeLive("protocol_" + code);
      self.postMessage({ t: "close", gen, code, reason: "Protocol violation" });
    } else if (session.can_tick()) {
      startTicking();
    }
  } else if (msg.t === "close") {
    if (msg.gen === pendingGen) pendingGen = 0;
    if (msg.gen === liveGen) closeLive("closed");
  } else if (msg.t === "visibility") {
    pageHidden = Boolean(msg.hidden);
    if (pageHidden) {
      stopTicking();
    } else if (liveGen && session && session.can_tick()) {
      startTicking();
    }
  } else if (msg.t === "slowdown") {
    testSlowdownRate = Math.max(1, Math.min(30, Number(msg.rate) || 1));
  }
});

boot().catch((err) => {
  fatal = err && err.message ? err.message : String(err);
  console.error("[preview worker] could not start:", err);
  self.postMessage({ t: "fatal", detail: fatal });
});
