// Probe whether headless Chromium on this machine supports WebGPU compute on a real GPU.
// Serves over loopback HTTP (127.0.0.1) so the page is a secure context (required for navigator.gpu).
// Usage: node tests/e2e/webgpu_probe.cjs --out out/webgpu_probe.json
"use strict";

const { chromium } = require("playwright");
const http = require("http");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const OUT = arg("--out", "out/webgpu_probe.json");

function startServer() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      res.end("<!doctype html><html><body>webgpu probe</body></html>");
    });
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      resolve({ srv, url: `http://127.0.0.1:${addr.port}/` });
    });
  });
}

async function testConfig(url, label, opts) {
  let browser;
  try {
    browser = await chromium.launch(opts);
    const ctx = await browser.newContext({ viewport: { width: 640, height: 480 } });
    const page = await ctx.newPage();
    await page.goto(url);
    const res = await page.evaluate(async () => {
      const isSecure = window.isSecureContext;
      if (!navigator.gpu) return { ok: false, isSecure, reason: "navigator.gpu missing" };
      const adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
      if (!adapter) return { ok: false, isSecure, reason: "requestAdapter returned null" };
      const info = adapter.info ? {
        vendor: adapter.info.vendor,
        architecture: adapter.info.architecture,
        device: adapter.info.device,
        description: adapter.info.description,
        isFallbackAdapter: adapter.isFallbackAdapter,
      } : { isFallbackAdapter: adapter.isFallbackAdapter };
      const features = Array.from(adapter.features || []);
      const limits = {
        maxStorageBufferBindingSize: adapter.limits.maxStorageBufferBindingSize,
        maxBufferSize: adapter.limits.maxBufferSize,
        maxComputeWorkgroupStorageSize: adapter.limits.maxComputeWorkgroupStorageSize,
        maxComputeInvocationsPerWorkgroup: adapter.limits.maxComputeInvocationsPerWorkgroup,
        maxComputeWorkgroupSizeX: adapter.limits.maxComputeWorkgroupSizeX,
        maxStorageBuffersPerShaderStage: adapter.limits.maxStorageBuffersPerShaderStage,
      };
      const reqFeatures = [];
      if (adapter.features.has("shader-f16")) reqFeatures.push("shader-f16");
      if (adapter.features.has("timestamp-query")) reqFeatures.push("timestamp-query");
      const device = await adapter.requestDevice({ requiredFeatures: reqFeatures });
      const code = `
        @group(0) @binding(0) var<storage, read_write> out: array<f32>;
        @compute @workgroup_size(64)
        fn main(@builtin(global_invocation_id) gid: vec3<u32>) {
          let i = gid.x;
          if (i < 256u) {
            out[i] = f32(i) * 2.0 + 1.0;
          }
        }
      `;
      const module = device.createShaderModule({ code });
      const pipeline = device.createComputePipeline({
        layout: "auto",
        compute: { module, entryPoint: "main" },
      });
      const buf = device.createBuffer({
        size: 256 * 4,
        usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC,
      });
      const readBuf = device.createBuffer({
        size: 256 * 4,
        usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ,
      });
      const bg = device.createBindGroup({
        layout: pipeline.getBindGroupLayout(0),
        entries: [{ binding: 0, resource: { buffer: buf } }],
      });
      const t0 = performance.now();
      const enc = device.createCommandEncoder();
      const pass = enc.beginComputePass();
      pass.setPipeline(pipeline);
      pass.setBindGroup(0, bg);
      pass.dispatchWorkgroups(4);
      pass.end();
      enc.copyBufferToBuffer(buf, 0, readBuf, 0, 256 * 4);
      device.queue.submit([enc.finish()]);
      await readBuf.mapAsync(GPUMapMode.READ);
      const arr = new Float32Array(readBuf.getMappedRange().slice(0));
      readBuf.unmap();
      const t1 = performance.now();
      let maxErr = 0;
      for (let i = 0; i < 256; i++) {
        maxErr = Math.max(maxErr, Math.abs(arr[i] - (i * 2 + 1)));
      }
      device.destroy();
      return {
        ok: maxErr === 0,
        isSecure,
        info,
        hasF16: features.includes("shader-f16"),
        hasTimestamp: features.includes("timestamp-query"),
        hasSubgroups: features.includes("subgroups"),
        features,
        limits,
        maxErr,
        dispatchReadbackMs: Math.round((t1 - t0) * 1000) / 1000,
      };
    });
    return { label, ...res };
  } catch (e) {
    return { label, ok: false, error: String(e).slice(0, 500) };
  } finally {
    if (browser) await browser.close();
  }
}

(async () => {
  const { srv, url } = await startServer();
  const baseMetal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu"];
  const configs = [
    { label: "headless-shell-metal", opts: { headless: true, args: baseMetal } },
    { label: "chromium-new-headless-metal", opts: { headless: true, channel: "chromium", args: baseMetal } },
    { label: "headless-shell-dawn-metal", opts: { headless: true, args: [...baseMetal, "--use-webgpu-adapter=default"] } },
    { label: "chromium-new-headless-dawn-metal", opts: { headless: true, channel: "chromium", args: [...baseMetal, "--use-webgpu-adapter=default"] } },
  ];
  const results = [];
  try {
    for (const c of configs) {
      const r = await testConfig(url, c.label, c.opts);
      results.push(r);
      console.log(c.label, JSON.stringify({
        ok: r.ok, isSecure: r.isSecure, info: r.info,
        hasF16: r.hasF16, hasTimestamp: r.hasTimestamp, hasSubgroups: r.hasSubgroups,
        limits: r.limits, dispatchReadbackMs: r.dispatchReadbackMs,
        reason: r.reason, error: r.error,
      }));
      if (r.ok && r.info && !r.info.isFallbackAdapter) break;
    }
  } finally {
    srv.close();
  }
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify({ date: new Date().toISOString(), results }, null, 2));
})().catch((e) => { console.error(e); process.exit(1); });
