/**
 * WebSocket connection manager implementing docs/PROTOCOL.md §1.6 and §3.
 */

import {
  CLOSE_CODE,
  DEFAULT_QUANT,
  DEFAULT_RECORDS,
  MSG,
  VersionMismatchError,
  decodeServerMessage,
  encodeCommand,
  encodeInput,
} from "./protocol.js";

const VERSION_RELOAD_KEY = "squishy_version_reloaded";
const UNLOCKS_STORAGE_KEY = "squishy_unlocked_tools";

/** @param {string} url */
const defaultSocketFactory = (url) => new WebSocket(url);
let socketFactory = defaultSocketFactory;

/**
 * Replace how ConnectionManager opens its socket. The factory takes the URL
 * and returns an object with the WebSocket interface (readyState, binaryType,
 * send, close, addEventListener for open/message/close/error). The web
 * preview uses this to talk to an in-browser server. Call it before the first
 * connect(). Pass null to restore `new WebSocket(url)`.
 * @param {((url: string) => WebSocket) | null} factory
 */
export function setSocketFactory(factory) {
  socketFactory = typeof factory === "function" ? factory : defaultSocketFactory;
}

export class ConnectionManager {
  /**
   * @param {{
   *   url: string,
   *   state: import("./state.js").ClientState,
   *   onStateChange: (connState: string, detail?: string) => void,
   *   onHello: (hello: any) => void,
   *   onScene: (scene: any) => void,
   *   onStatus: (status: any) => void,
   *   onStats: (stats: any) => void,
   *   onReply: (reply: any) => void,
   * }} opts
   */
  constructor(opts) {
    this.url = opts.url;
    this.state = opts.state;
    this.onStateChange = opts.onStateChange;
    this.onHello = opts.onHello;
    this.onScene = opts.onScene;
    this.onStatus = opts.onStatus;
    this.onStats = opts.onStats;
    this.onReply = opts.onReply;

    /** @type {WebSocket | null} */
    this.ws = null;
    this.seq = 0;
    this.connectionState = "connecting";
    /** @type {string | null} */
    this.initialBuild = null;
    this.reconnectTimer = null;
    this.watchdogTimer = null;
    this.statsReportTimer = null;
    this.closedByApp = false;
    this._restoringUnlocks = false;
    this._unlocksRestoredOnce = false;

    /** @type {Map<number, {resolve: Function, reject: Function}>} */
    this.pendingReplies = new Map();

    // Input rate limiting (<= 120 Hz, edge transitions never dropped)
    this.lastInputSendMs = 0;
    this.lastSentButtons = 0;
    this.lastSentKey = "";
    /** @type {any} */
    this.queuedInput = null;
    this.inputFlushTimer = null;

    this.state.onRequestResync = () => {
      this.sendCommand({ cmd: "resync" }).catch(() => {});
    };
  }

  connect() {
    this._clearTimers();
    this.closedByApp = false;
    this._setConnState("connecting", "Connecting to Squishy Studio server...");

    const ws = socketFactory(this.url);
    ws.binaryType = "arraybuffer";
    this.ws = ws;

    ws.addEventListener("open", () => {
      if (this.ws !== ws) return;
      this.seq = 0;
      this.lastSentButtons = 0;
      this.lastSentKey = "";
      this._setConnState("loading", "Connected, waiting for server...");
      this._startTimers();
    });

    ws.addEventListener("message", (ev) => {
      if (this.ws !== ws) return;
      if (!(ev.data instanceof ArrayBuffer)) return;
      this._handleMessage(ev.data);
    });

    ws.addEventListener("close", (ev) => {
      if (this.ws !== ws) return;
      this.ws = null;
      this._clearTimers();
      for (const [, p] of this.pendingReplies) {
        p.reject(new Error(`Socket closed (${ev.code})`));
      }
      this.pendingReplies.clear();

      if (this.closedByApp) return;

      if (ev.code === CLOSE_CODE.REPLACED) {
        this._setConnState("replaced", "Open in another tab.");
      } else if (ev.code === CLOSE_CODE.VERSION) {
        this._handleVersionMismatch();
      } else if (ev.code === CLOSE_CODE.LIMIT_OR_MALFORMED) {
        this._setConnState("error", "Connection closed by server (protocol limit or malformed message).");
      } else {
        this._setConnState("disconnected", "Connection lost. Retrying every second...");
        this.reconnectTimer = setTimeout(() => this.connect(), 1000);
      }
    });

    ws.addEventListener("error", () => {
      // Browser fires close immediately after error; handled there.
    });
  }

  takeControl() {
    if (this.ws) {
      this.closedByApp = true;
      this.ws.close();
      this.ws = null;
    }
    this.connect();
  }

  _handleVersionMismatch() {
    try {
      if (!sessionStorage.getItem(VERSION_RELOAD_KEY)) {
        sessionStorage.setItem(VERSION_RELOAD_KEY, "1");
        window.location.reload();
        return;
      }
    } catch {
      // sessionStorage unavailable
    }
    this._setConnState("error", "Protocol version mismatch with server.");
  }

  /** @param {ArrayBuffer} buf */
  _handleMessage(buf) {
    const recvMs = performance.now();
    const hello = this.state.hello;
    let msg;
    try {
      msg = decodeServerMessage(buf, {
        records: hello?.records || DEFAULT_RECORDS,
        quant: hello?.quant || DEFAULT_QUANT,
      });
    } catch (err) {
      if (err instanceof VersionMismatchError) {
        if (this.ws) this.ws.close(CLOSE_CODE.VERSION);
        this._handleVersionMismatch();
        return;
      }
      console.error("[protocol] Decode error:", err);
      return;
    }

    switch (msg.type) {
      case MSG.HELLO: {
        try {
          sessionStorage.removeItem(VERSION_RELOAD_KEY);
        } catch {
          // ignore
        }
        const build = msg.payload.build;
        if (this.initialBuild === null) {
          this.initialBuild = build;
        } else if (build && build !== this.initialBuild) {
          window.location.reload();
          return;
        }
        this.state.applyHello(msg.payload);
        this.onHello(msg.payload);
        // Restore locally saved unlocks once per session (§2.6)
        if (!this._unlocksRestoredOnce) {
          this._unlocksRestoredOnce = true;
          try {
            const saved = localStorage.getItem(UNLOCKS_STORAGE_KEY);
            if (saved) {
              const tools = JSON.parse(saved);
              if (Array.isArray(tools) && tools.length > 0) {
                this._restoringUnlocks = true;
                this.sendCommand({ cmd: "restore_unlocks", tools })
                  .catch(() => {})
                  .finally(() => {
                    this._restoringUnlocks = false;
                  });
              }
            }
          } catch {
            // ignore
          }
        }
        break;
      }
      case MSG.STATUS: {
        this.state.status = msg.payload;
        const phase = msg.payload.phase;
        if (phase === "loading") {
          this._setConnState("loading", msg.payload.detail || "Loading...");
        } else if (phase === "busy") {
          this._setConnState("busy", msg.payload.detail || "Updating solver...");
        } else if (phase === "ready") {
          this._setConnState("ready", "");
        } else if (phase === "error") {
          this._setConnState("error", msg.payload.detail || "Server error");
        }
        this.onStatus(msg.payload);
        break;
      }
      case MSG.SCENE: {
        this.state.scene = msg.payload;
        if (Array.isArray(msg.payload.unlocked_tools) && !this._restoringUnlocks) {
          try {
            localStorage.setItem(UNLOCKS_STORAGE_KEY, JSON.stringify(msg.payload.unlocked_tools));
          } catch {
            // ignore
          }
        }
        this.onScene(msg.payload);
        break;
      }
      case MSG.TOPOLOGY:
        this.state.applyTopology(msg);
        break;
      case MSG.TOPO_DIFF:
        this.state.applyTopoDiff(msg);
        break;
      case MSG.VERTEX_ATTR:
        this.state.applyVertexAttr(msg);
        break;
      case MSG.SNAPSHOT:
        if (this.connectionState === "not_responding") {
          this._setConnState("ready", "");
        }
        this.state.applySnapshot(msg, recvMs);
        break;
      case MSG.STATS:
        this.state.stats = msg.payload;
        this.onStats(msg.payload);
        break;
      case MSG.REPLY: {
        const pending = this.pendingReplies.get(msg.payload.seq);
        if (pending) {
          this.pendingReplies.delete(msg.payload.seq);
          pending.resolve(msg.payload);
        }
        this.onReply(msg.payload);
        break;
      }
      case MSG.METRICS:
        this.state.lastMetrics = msg.payload;
        break;
      default:
        // Unknown message type ignored per §1.5
        break;
    }
  }

  /**
   * Send a COMMAND message and resolve when the matching REPLY arrives.
   * @param {Record<string, unknown>} payload
   */
  sendCommand(payload) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      return Promise.reject(new Error("WebSocket not open"));
    }
    this.seq = (this.seq + 1) >>> 0;
    const seq = this.seq;
    const sendMs = performance.now();
    this.state.recordInputSent(seq, sendMs);
    this.ws.send(encodeCommand(seq, payload));
    return new Promise((resolve, reject) => {
      this.pendingReplies.set(seq, { resolve, reject });
    });
  }

  /**
   * Send an INPUT message, respecting the 120 Hz cap while never dropping
   * button press/release edges (§3.1).
   * @param {Omit<Parameters<typeof encodeInput>[0], "seq" | "client_ms">} inp
   */
  sendInput(inp) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    const buttonEdge = inp.buttons !== this.lastSentButtons;
    const key = [
      inp.ray_origin[0].toFixed(4),
      inp.ray_origin[1].toFixed(4),
      inp.ray_origin[2].toFixed(4),
      inp.ray_dir[0].toFixed(4),
      inp.ray_dir[1].toFixed(4),
      inp.ray_dir[2].toFixed(4),
      inp.cam_forward[0].toFixed(4),
      inp.cam_forward[1].toFixed(4),
      inp.cam_forward[2].toFixed(4),
      inp.depth_offset.toFixed(4),
      inp.buttons,
      inp.modifiers,
      inp.tool,
      inp.pick_vertex ?? 0xffffffff,
    ].join("|");

    if (!buttonEdge && key === this.lastSentKey) return;

    const now = performance.now();
    const minIntervalMs = 1000 / 115; // safely <= 120/s
    if (buttonEdge || now - this.lastInputSendMs >= minIntervalMs) {
      if (this.inputFlushTimer) {
        clearTimeout(this.inputFlushTimer);
        this.inputFlushTimer = null;
      }
      this.queuedInput = null;
      this._transmitInput(inp, key, now);
    } else {
      this.queuedInput = { inp, key };
      if (!this.inputFlushTimer) {
        const wait = Math.max(1, minIntervalMs - (now - this.lastInputSendMs));
        this.inputFlushTimer = setTimeout(() => {
          this.inputFlushTimer = null;
          if (this.queuedInput && this.ws && this.ws.readyState === WebSocket.OPEN) {
            const q = this.queuedInput;
            this.queuedInput = null;
            this._transmitInput(q.inp, q.key, performance.now());
          }
        }, wait);
      }
    }
  }

  _transmitInput(inp, key, nowMs) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    this.seq = (this.seq + 1) >>> 0;
    const seq = this.seq;
    this.lastInputSendMs = nowMs;
    this.lastSentButtons = inp.buttons;
    this.lastSentKey = key;
    this.state.recordInputSent(seq, nowMs);
    this.ws.send(
      encodeInput({
        ...inp,
        seq,
        client_ms: Math.floor(nowMs) >>> 0,
      })
    );
  }

  _setConnState(next, detail = "") {
    this.connectionState = next;
    this.onStateChange(next, detail);
  }

  _startTimers() {
    // Watchdog: 2 s with no SNAPSHOT when ready and not busy -> "Server not responding" (§1.6)
    this.watchdogTimer = setInterval(() => {
      if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
      if (this.connectionState !== "ready") return;
      if (this.state.lastSnapshotRecvMs <= 0) return;
      if (performance.now() - this.state.lastSnapshotRecvMs > 2000) {
        this._setConnState("not_responding", "Server not responding...");
      }
    }, 500);

    // 1 Hz client_stats report (§3.2)
    this.statsReportTimer = setInterval(() => {
      if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
      if (this.connectionState !== "ready") return;
      const summary = this.state.getTimingSummary();
      this.sendCommand({
        cmd: "client_stats",
        frame_ms_p95: Number(summary.frameMsP95.toFixed(2)),
        latency_ms_p50: Number(summary.latencyMsP50.toFixed(2)),
        latency_ms_p95: Number(summary.latencyMsP95.toFixed(2)),
      }).catch(() => {});
    }, 1000);
  }

  _clearTimers() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.watchdogTimer) {
      clearInterval(this.watchdogTimer);
      this.watchdogTimer = null;
    }
    if (this.statsReportTimer) {
      clearInterval(this.statsReportTimer);
      this.statsReportTimer = null;
    }
    if (this.inputFlushTimer) {
      clearTimeout(this.inputFlushTimer);
      this.inputFlushTimer = null;
    }
  }
}
