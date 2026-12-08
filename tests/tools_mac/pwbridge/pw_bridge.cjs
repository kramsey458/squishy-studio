"use strict";
/**
 * The Node side of the Playwright bridge for the Mac lab (tests/tools_mac/pwbridge/README in
 * playwright/sync_api.py). The Macs have Playwright for Node only (~/boop/node), so the project's Python
 * browser proofs talk to this process over its stdin and stdout: one JSON request a line, one JSON
 * answer a line. Each answer carries the page events (console, pageerror) that came since the last one.
 *
 * On macOS the browser runs headless with ANGLE on Metal (the real GPU, docs/worklog/mac-lab.md 3):
 * a job has no GUI session.
 */

const { chromium } = require("playwright");
const readline = require("readline");
const zlib = require("zlib");

const objs = new Map();
let nextId = 1;
let events = [];

function put(o) {
  const id = nextId++;
  objs.set(id, o);
  return id;
}

function get(id) {
  const o = objs.get(id);
  if (!o) throw new Error(`no object ${id}`);
  return o;
}

// A string that is a function literal goes to the page as a function (Python's evaluate calls a
// function expression; Node's evaluates a string as an expression). A function literal has no side
// effect when it is made here.
const FN_RE = /^\s*(async\s+)?(function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)/;
function pageFn(js) {
  if (typeof js === "string" && FN_RE.test(js)) {
    // eslint-disable-next-line no-eval
    const f = (0, eval)(`(${js})`);
    if (typeof f === "function") return f;
  }
  return js;
}

/** A PNG (8-bit RGB or RGBA, not interlaced: Chromium's screenshots) to raw RGB, base64. */
function pngToRgb(buf) {
  let p = 8;
  let w = 0;
  let h = 0;
  let ct = 0;
  const idat = [];
  while (p < buf.length) {
    const len = buf.readUInt32BE(p);
    const type = buf.toString("ascii", p + 4, p + 8);
    const data = buf.subarray(p + 8, p + 8 + len);
    if (type === "IHDR") {
      w = data.readUInt32BE(0);
      h = data.readUInt32BE(4);
      if (data[8] !== 8 || data[12] !== 0) return null;
      ct = data[9];
    } else if (type === "IDAT") idat.push(data);
    else if (type === "IEND") break;
    p += 12 + len;
  }
  const bpp = ct === 6 ? 4 : ct === 2 ? 3 : 0;
  if (!bpp) return null;
  const raw = zlib.inflateSync(Buffer.concat(idat));
  const stride = w * bpp;
  const cur = Buffer.alloc(stride * h);
  for (let y = 0; y < h; y++) {
    const f = raw[y * (stride + 1)];
    const src = y * (stride + 1) + 1;
    const o = y * stride;
    for (let i = 0; i < stride; i++) {
      const x = raw[src + i];
      const a = i >= bpp ? cur[o + i - bpp] : 0;
      const b = y > 0 ? cur[o - stride + i] : 0;
      const c = i >= bpp && y > 0 ? cur[o - stride + i - bpp] : 0;
      let v;
      if (f === 0) v = x;
      else if (f === 1) v = x + a;
      else if (f === 2) v = x + b;
      else if (f === 3) v = x + ((a + b) >> 1);
      else {
        const pp = a + b - c;
        const pa = Math.abs(pp - a);
        const pb = Math.abs(pp - b);
        const pc = Math.abs(pp - c);
        v = x + (pa <= pb && pa <= pc ? a : pb <= pc ? b : c);
      }
      cur[o + i] = v & 0xff;
    }
  }
  let rgb = cur;
  if (bpp === 4) {
    rgb = Buffer.alloc(w * h * 3);
    for (let i = 0, j = 0; i < cur.length; i += 4, j += 3) {
      rgb[j] = cur[i];
      rgb[j + 1] = cur[i + 1];
      rgb[j + 2] = cur[i + 2];
    }
  }
  return { w, h, rgb: rgb.toString("base64") };
}

function camel(s) {
  return String(s).replace(/_([a-z])/g, (_, c) => c.toUpperCase());
}

async function handle(m) {
  switch (m.op) {
    case "launch": {
      const args = (m.args || []).slice();
      let headless = Boolean(m.headless);
      if (process.platform === "darwin") {
        headless = true;
        if (!args.some((a) => a.startsWith("--use-angle"))) args.push("--use-angle=metal");
      }
      return put(await chromium.launch({ headless, args }));
    }
    case "new_context":
      return put(await get(m.id).newContext(m.opts || {}));
    case "new_page": {
      const pg = await get(m.id).newPage();
      const pid = put(pg);
      pg.on("console", (msg) => events.push({ page: pid, type: "console", data: { type: msg.type(), text: msg.text() } }));
      pg.on("pageerror", (e) => events.push({ page: pid, type: "pageerror", data: String((e && e.message) || e) }));
      return pid;
    }
    case "close":
      await get(m.id).close();
      objs.delete(m.id);
      return null;
    case "goto":
      await get(m.id).goto(m.url, m.opts || {});
      return null;
    case "wait_for_function":
      await get(m.id).waitForFunction(pageFn(m.js), m.arg, m.opts || {});
      return null;
    case "evaluate":
      return await get(m.id).evaluate(pageFn(m.js), m.arg);
    case "click":
      await get(m.id).click(m.sel, m.opts || {});
      return null;
    case "screenshot": {
      // The pixels only when the caller reads them (a screenshot to a file needs only the PNG)
      const buf = await get(m.id).screenshot(m.opts || {});
      return { png: buf.toString("base64"), raw: m.decode ? pngToRgb(buf) : null };
    }
    case "wait_for_timeout":
      await get(m.id).waitForTimeout(m.ms);
      return null;
    case "mouse":
      await get(m.id).mouse[m.fn](...(m.args || []));
      return null;
    case "keyboard":
      await get(m.id).keyboard[m.fn](...(m.args || []));
      return null;
    case "locator": {
      const loc = get(m.id).locator(m.sel);
      return await loc[camel(m.fn)](...(m.args || []));
    }
    case "viewport":
      return get(m.id).viewportSize();
    default:
      throw new Error(`unknown op ${m.op}`);
  }
}

const rl = readline.createInterface({ input: process.stdin });
let chain = Promise.resolve();
rl.on("line", (line) => {
  chain = chain.then(async () => {
    let m;
    try {
      m = JSON.parse(line);
    } catch {
      return;
    }
    const out = { seq: m.seq };
    try {
      const r = await handle(m);
      out.ok = true;
      out.result = r === undefined ? null : r;
    } catch (e) {
      out.ok = false;
      out.error = String((e && e.stack) || e);
      out.timeout = Boolean(e && e.name === "TimeoutError");
    }
    out.events = events;
    events = [];
    process.stdout.write(JSON.stringify(out) + "\n");
  });
});
rl.on("close", async () => {
  await chain;
  for (const o of objs.values()) {
    if (o && typeof o.close === "function" && o.constructor && o.constructor.name === "Browser") {
      try {
        await o.close();
      } catch {
        // gone
      }
    }
  }
  process.exit(0);
});
