// Tests for the web preview socket (client/src/local_socket.js) and the socket
// factory hook of ConnectionManager (client/src/connection.js). No worker and
// no browser: a fake port plays the worker side of the message format.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { ConnectionManager, setSocketFactory } from "../../client/src/connection.js";
import { LocalHub, LocalSocket } from "../../client/src/local_socket.js";
import { ClientState } from "../../client/src/state.js";
import { MSG } from "../../client/src/protocol.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES_DIR = path.join(__dirname, "fixtures");
const manifest = JSON.parse(fs.readFileSync(path.join(FIXTURES_DIR, "manifest.json"), "utf8"));

function fixture(name) {
  const buf = fs.readFileSync(path.join(FIXTURES_DIR, manifest[name].file));
  const ab = new ArrayBuffer(buf.byteLength);
  new Uint8Array(ab).set(buf);
  return ab;
}

/** The worker side: records page messages, sends worker messages asynchronously. */
class FakePort extends EventTarget {
  constructor() {
    super();
    this.sent = [];
    this.transfers = [];
  }
  postMessage(msg, transfer = []) {
    this.sent.push(msg);
    this.transfers.push(transfer);
  }
  fromWorker(msg) {
    setTimeout(() => this.dispatchEvent(Object.assign(new Event("message"), { data: msg })), 0);
  }
}

const tick = () => new Promise((r) => setTimeout(r, 5));

test("LocalSocket: open, ordered binary messages, send with transfer, close", async () => {
  const port = new FakePort();
  const hub = new LocalHub(port);
  const sock = hub.open("ws://ignored/ws");
  assert.equal(sock.readyState, LocalSocket.CONNECTING);
  assert.deepEqual(port.sent[0], { t: "connect", gen: 1 });
  assert.throws(() => sock.send(new Uint8Array(4)), /connecting/);

  const events = [];
  sock.addEventListener("open", () => events.push("open"));
  sock.onmessage = (ev) => events.push(new Uint8Array(ev.data)[0]);
  sock.addEventListener("close", (ev) => events.push(`close:${ev.code}`));

  port.fromWorker({ t: "open", gen: 1 });
  const a = new Uint8Array([1, 2]).buffer;
  const b = new Uint8Array([3]).buffer;
  port.fromWorker({ t: "frames", gen: 1, bufs: [a, b] });
  port.fromWorker({ t: "frames", gen: 99, bufs: [new Uint8Array([7]).buffer] }); // other socket: ignored
  await tick();
  assert.equal(sock.readyState, LocalSocket.OPEN);
  assert.equal(sock.readyState, sock.OPEN);
  assert.deepEqual(events, ["open", 1, 3]);

  const view = new Uint8Array([9, 8, 7, 6]).subarray(1, 3);
  sock.send(view);
  const sendMsg = port.sent.at(-1);
  assert.equal(sendMsg.t, "send");
  assert.equal(sendMsg.gen, 1);
  assert.deepEqual(Array.from(new Uint8Array(sendMsg.buf)), [8, 7]);
  assert.equal(port.transfers.at(-1)[0], sendMsg.buf);

  sock.close();
  assert.equal(sock.readyState, LocalSocket.CLOSING);
  assert.deepEqual(port.sent.at(-1), { t: "close", gen: 1, code: 1000 });
  await tick();
  assert.equal(sock.readyState, LocalSocket.CLOSED);
  assert.deepEqual(events.slice(-1), ["close:1000"]);
  sock.send(new Uint8Array(1)); // closed: ignored, no throw
  assert.equal(port.sent.at(-1).t, "close");
});

test("LocalSocket: server close code reaches the socket; new socket gets a new generation", async () => {
  const port = new FakePort();
  const hub = new LocalHub(port);
  const s1 = hub.open("x");
  port.fromWorker({ t: "open", gen: 1 });
  port.fromWorker({ t: "close", gen: 1, code: 4004, reason: "Protocol violation" });
  let closeCode = 0;
  s1.addEventListener("close", (ev) => (closeCode = ev.code));
  await tick();
  assert.equal(closeCode, 4004);
  assert.equal(s1.readyState, LocalSocket.CLOSED);
  const s2 = hub.open("x");
  assert.deepEqual(port.sent.at(-1), { t: "connect", gen: 2 });
  port.fromWorker({ t: "frames", gen: 1, bufs: [new Uint8Array([5]).buffer] });
  let got = 0;
  s2.addEventListener("message", () => got++);
  await tick();
  assert.equal(got, 0);
});

test("LocalHub: progress, perf and fatal events", async () => {
  const port = new FakePort();
  const hub = new LocalHub(port);
  const seen = [];
  hub.addEventListener("progress", (ev) => seen.push(["progress", ev.detail.fraction]));
  hub.addEventListener("perf", (ev) => seen.push(["perf", ev.detail.tick_hz]));
  hub.addEventListener("fatal", (ev) => seen.push(["fatal", ev.detail.detail]));
  port.fromWorker({ t: "progress", fraction: 0.4, detail: "x" });
  port.fromWorker({ t: "perf", tick_hz: 60 });
  port.fromWorker({ t: "fatal", detail: "offline" });
  await tick();
  assert.deepEqual(seen, [["progress", 0.4], ["perf", 60], ["fatal", "offline"]]);
  assert.equal(hub.fatal, "offline");
  assert.equal(hub.lastPerf.tick_hz, 60);
});

test("ConnectionManager uses the socket factory and decodes frames from a LocalSocket", async () => {
  const port = new FakePort();
  const hub = new LocalHub(port);
  const urls = [];
  setSocketFactory((url) => {
    urls.push(url);
    return hub.open(url);
  });
  try {
    const state = new ClientState();
    const conn = [];
    let hello = null;
    let status = null;
    const cm = new ConnectionManager({
      url: "ws://preview.invalid/ws",
      state,
      onStateChange: (s) => conn.push(s),
      onHello: (h) => (hello = h),
      onScene: () => {},
      onStatus: (s) => (status = s),
      onStats: () => {},
      onReply: () => {},
    });
    cm.connect();
    assert.deepEqual(urls, ["ws://preview.invalid/ws"]);
    port.fromWorker({ t: "open", gen: 1 });
    port.fromWorker({ t: "frames", gen: 1, bufs: [fixture("hello"), fixture("status")] });
    await tick();
    assert.ok(hello, "HELLO decoded");
    assert.ok(status, "STATUS decoded");
    assert.ok(conn.includes("loading"));

    const reply = cm.sendCommand({ cmd: "reset" });
    const sendMsg = port.sent.at(-1);
    assert.equal(sendMsg.t, "send");
    assert.equal(new Uint8Array(sendMsg.buf)[1], MSG.COMMAND);
    cm.closedByApp = true;
    cm._clearTimers();
    cm.ws.close();
    await assert.rejects(reply);
  } finally {
    setSocketFactory(null);
  }
});

test("setSocketFactory(null) restores new WebSocket(url)", () => {
  setSocketFactory(null);
  const OrigWS = globalThis.WebSocket;
  const made = [];
  globalThis.WebSocket = class FakeWS extends EventTarget {
    static OPEN = 1;
    constructor(url) {
      super();
      made.push(url);
      this.readyState = 0;
    }
    close() {}
  };
  try {
    const cm = new ConnectionManager({
      url: "ws://127.0.0.1:1/ws",
      state: new ClientState(),
      onStateChange: () => {},
      onHello: () => {},
      onScene: () => {},
      onStatus: () => {},
      onStats: () => {},
      onReply: () => {},
    });
    cm.connect();
    assert.deepEqual(made, ["ws://127.0.0.1:1/ws"]);
    cm.closedByApp = true;
    cm._clearTimers();
  } finally {
    globalThis.WebSocket = OrigWS;
  }
});
