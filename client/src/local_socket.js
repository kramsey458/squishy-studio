/**
 * A WebSocket-shaped object over postMessage, for the static web preview.
 *
 * The server (server/web_entry.py in Pyodide) runs in a Web Worker
 * (preview_worker.js). LocalHub owns that worker and hands out LocalSocket
 * objects: one per ConnectionManager.connect(). Each socket has a generation
 * number, so frames of an old socket never reach a new one.
 *
 * Worker messages (worker -> page):
 *   {t: "progress", fraction, detail}       runtime download, before any socket opens
 *   {t: "open", gen}                         the server accepted socket `gen`
 *   {t: "frames", gen, bufs: ArrayBuffer[]}  server-to-client wire frames, in order
 *   {t: "close", gen, code, reason}          the server closed socket `gen`
 *   {t: "perf", ...}                         tick timing, about once a second
 *   {t: "fatal", detail}                     the runtime could not start
 * Page messages (page -> worker):
 *   {t: "connect", gen} | {t: "send", gen, buf} | {t: "close", gen, code} | {t: "visibility", hidden}
 *   {t: "beat"}   one on each animation frame: the frame clock of the worker's ticks
 *
 * Binary frames cross as transferable ArrayBuffers in both directions.
 */

const BEAT = Object.freeze({ t: "beat" });

const CONNECTING = 0;
const OPEN = 1;
const CLOSING = 2;
const CLOSED = 3;

function makeCloseEvent(code, reason, wasClean) {
  if (typeof CloseEvent === "function") {
    try {
      return new CloseEvent("close", { code, reason, wasClean });
    } catch {
      // fall through
    }
  }
  const ev = new Event("close");
  Object.defineProperties(ev, {
    code: { value: code },
    reason: { value: reason },
    wasClean: { value: wasClean },
  });
  return ev;
}

function makeMessageEvent(data) {
  if (typeof MessageEvent === "function") {
    return new MessageEvent("message", { data });
  }
  const ev = new Event("message");
  Object.defineProperty(ev, "data", { value: data });
  return ev;
}

/** Copy any binary view into a fresh ArrayBuffer that can be transferred. */
function toTransferableBuffer(data) {
  if (data instanceof ArrayBuffer) return data.slice(0);
  if (ArrayBuffer.isView(data)) {
    return data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength);
  }
  throw new TypeError("LocalSocket.send accepts ArrayBuffer or a typed array only");
}

export class LocalSocket extends EventTarget {
  static CONNECTING = CONNECTING;
  static OPEN = OPEN;
  static CLOSING = CLOSING;
  static CLOSED = CLOSED;

  /**
   * @param {string} url
   * @param {LocalHub} hub
   * @param {number} gen
   */
  constructor(url, hub, gen) {
    super();
    this.url = url;
    this.protocol = "";
    this.extensions = "";
    this.binaryType = "arraybuffer";
    this.bufferedAmount = 0;
    this.readyState = CONNECTING;
    this.onopen = null;
    this.onmessage = null;
    this.onclose = null;
    this.onerror = null;
    this._hub = hub;
    this._gen = gen;
  }

  get CONNECTING() {
    return CONNECTING;
  }
  get OPEN() {
    return OPEN;
  }
  get CLOSING() {
    return CLOSING;
  }
  get CLOSED() {
    return CLOSED;
  }

  /** @param {ArrayBuffer | ArrayBufferView} data */
  send(data) {
    if (this.readyState === CONNECTING) {
      throw new DOMException("LocalSocket is still connecting", "InvalidStateError");
    }
    if (this.readyState !== OPEN) return;
    const buf = toTransferableBuffer(data);
    this._hub._post({ t: "send", gen: this._gen, buf }, [buf]);
  }

  close(code = 1000, reason = "") {
    if (this.readyState === CLOSING || this.readyState === CLOSED) return;
    this.readyState = CLOSING;
    this._hub._post({ t: "close", gen: this._gen, code });
    // A real WebSocket fires close asynchronously after the handshake.
    setTimeout(() => this._finishClose(code, reason, true), 0);
  }

  _emit(ev) {
    const handler = this["on" + ev.type];
    if (typeof handler === "function") handler.call(this, ev);
    this.dispatchEvent(ev);
  }

  _open() {
    if (this.readyState !== CONNECTING) return;
    this.readyState = OPEN;
    this._emit(new Event("open"));
  }

  _deliver(buf) {
    if (this.readyState !== OPEN) return;
    this._emit(makeMessageEvent(buf));
  }

  _finishClose(code, reason, wasClean) {
    if (this.readyState === CLOSED) return;
    this.readyState = CLOSED;
    this._hub._forget(this._gen);
    this._emit(makeCloseEvent(code, reason, wasClean));
  }
}

/**
 * Owns the worker port and routes its messages to the live LocalSocket.
 * `port` is a Worker (or anything with postMessage and addEventListener).
 */
export class LocalHub extends EventTarget {
  constructor(port) {
    super();
    this.port = port;
    this._nextGen = 1;
    /** @type {Map<number, LocalSocket>} */
    this._sockets = new Map();
    this.fatal = null;
    this.lastPerf = null;
    port.addEventListener("message", (ev) => this._onMessage(ev.data));
    if (typeof port.start === "function") port.start();
  }

  /** Socket factory for setSocketFactory(). @param {string} url */
  open(url) {
    const gen = this._nextGen++;
    const sock = new LocalSocket(url, this, gen);
    this._sockets.set(gen, sock);
    this._post({ t: "connect", gen });
    return sock;
  }

  /**
   * The room for the session, {width, height} in m (client/src/camera_fit.js
   * pickRoom). Send it before the first open(); the worker keeps the first one.
   */
  setRoom(room) {
    this._post({ t: "room", width: Number(room?.width), height: Number(room?.height) });
  }

  /** Inform the worker when the page goes to the background or returns. */
  setVisibility(hidden) {
    this._post({ t: "visibility", hidden: Boolean(hidden) });
  }

  /** The frame clock: a tick that is due starts at once (preview_worker.js onBeat). */
  beat() {
    this.port.postMessage(BEAT);
  }

  /** Test hook: simulate slower CPU inside the worker (1 = normal speed). */
  setWorkerSlowdown(rate) {
    this._post({ t: "slowdown", rate: Number(rate) || 1 });
  }

  _post(msg, transfer) {
    this.port.postMessage(msg, transfer || []);
  }

  _forget(gen) {
    this._sockets.delete(gen);
  }

  _onMessage(msg) {
    if (!msg || typeof msg !== "object") return;
    switch (msg.t) {
      case "open": {
        this._sockets.get(msg.gen)?._open();
        break;
      }
      case "frames": {
        const sock = this._sockets.get(msg.gen);
        if (!sock) break;
        for (const buf of msg.bufs) sock._deliver(buf);
        break;
      }
      case "close": {
        this._sockets.get(msg.gen)?._finishClose(msg.code, msg.reason || "", true);
        break;
      }
      case "progress":
        this.dispatchEvent(Object.assign(new Event("progress"), { detail: msg }));
        break;
      case "perf":
        this.lastPerf = msg;
        this.dispatchEvent(Object.assign(new Event("perf"), { detail: msg }));
        break;
      case "fatal":
        this.fatal = msg.detail;
        this.dispatchEvent(Object.assign(new Event("fatal"), { detail: msg }));
        break;
      default:
        break;
    }
  }
}
