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
 * Pacing follows GameServer "wall" mode: one tick every 1/tick_hz seconds;
 * a tick that overruns starts the next one at once and never catches up.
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

let pyodide = null;
let session = null;
let tickHz = 60;
let booted = false;
let fatal = null;

/** Live socket generation (0 = none) and connects that wait for boot. */
let liveGen = 0;
let pendingGen = 0;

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

async function boot() {
  postProgress(true);
  const manifestResp = await nativeFetch(MANIFEST_URL);
  if (!manifestResp.ok) throw new Error(`HTTP ${manifestResp.status} for py/manifest.json`);
  const manifest = await manifestResp.json();
  expectedBytes = RUNTIME_BYTES + manifest.files.reduce((a, f) => a + f.size, 0);

  const mod = await import(`${PYODIDE_BASE}pyodide.mjs`);
  pyodide = await mod.loadPyodide({ indexURL: PYODIDE_BASE, stdout: () => {}, stderr: (s) => console.warn(s) });
  stageDetail = "Loading numpy";
  postProgress(true);
  await pyodide.loadPackage("numpy", { messageCallback: () => {}, errorCallback: (s) => console.warn(s) });

  stageDetail = "Loading Boop's mesh and the server code";
  postProgress(true);
  // One file at a time: a few small files, and small static servers like it better.
  for (const f of manifest.files) {
    const data = await fetchBytes(new URL(f.path, PY_ROOT_URL));
    const full = `${FS_ROOT}/${f.path}`;
    pyodide.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
    pyodide.FS.writeFile(full, data);
  }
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
  const webEntry = pyodide.pyimport("server.web_entry");
  session = webEntry.WebSession.callKwargs(FS_ROOT, {
    seed: 1,
    position_encoding: "f32",
    build: manifest.build || "web-preview",
    load_offset: LOAD_SHARE,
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
// Tick loop (wall pacing)
// ---------------------------------------------------------------------------

let tickTimer = null;
let nextDeadline = 0;
const perf = { ticks: 0, costSum: 0, costs: [], pySum: 0, windowStart: 0 };

function startTicking() {
  if (tickTimer !== null) return;
  nextDeadline = performance.now();
  perf.windowStart = nextDeadline;
  tickTimer = setTimeout(tickOnce, 0);
}

function stopTicking() {
  if (tickTimer !== null) clearTimeout(tickTimer);
  tickTimer = null;
}

function reportPerf(now) {
  const n = perf.costs.length;
  if (n === 0) return;
  const sorted = perf.costs.slice().sort((a, b) => a - b);
  const seconds = (now - perf.windowStart) / 1000;
  self.postMessage({
    t: "perf",
    tick_hz: tickHz,
    ticks_per_s: n / seconds,
    tick_ms_mean: perf.costSum / n,
    tick_ms_p50: sorted[Math.floor(n * 0.5)],
    tick_ms_p95: sorted[Math.min(n - 1, Math.floor(n * 0.95))],
    py_tick_ms_mean: perf.pySum / n,
    total_ticks: perf.ticks,
  });
  perf.costs.length = 0;
  perf.costSum = 0;
  perf.pySum = 0;
  perf.windowStart = now;
}

function tickOnce() {
  tickTimer = null;
  if (!liveGen || !session || !session.can_tick()) return;
  const t0 = performance.now();
  let packed;
  try {
    packed = session.tick_packed();
  } catch (err) {
    console.error("[preview worker] tick failed:", err);
    return;
  }
  postPacked(liveGen, packed);
  const t1 = performance.now();
  const cost = t1 - t0;
  perf.ticks += 1;
  perf.costSum += cost;
  perf.costs.push(cost);
  perf.pySum += session.last_tick_ms;
  if (t1 - perf.windowStart >= 1000) reportPerf(t1);

  const period = 1000 / tickHz;
  nextDeadline += period;
  if (t1 >= nextDeadline) nextDeadline = t1;
  tickTimer = setTimeout(tickOnce, Math.max(0, nextDeadline - performance.now()));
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
  if (msg.t === "connect") {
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
  }
});

boot().catch((err) => {
  fatal = err && err.message ? err.message : String(err);
  console.error("[preview worker] could not start:", err);
  self.postMessage({ t: "fatal", detail: fatal });
});
