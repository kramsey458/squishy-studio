// SPDX-License-Identifier: Apache-2.0
/**
 * Dedicated module Web Worker running WebGpuPort (NeDO neural soft-body solver
 * + one-pass self-contact + DAT + Galilean co-moving frame) off the main thread.
 *
 * Talks to client/src/local_socket.js (LocalHub / LocalSocket) using zero-copy
 * transferable ArrayBuffers so the existing Squishy Studio client runs unchanged.
 */

import { WebGpuPort } from "./webgpu_hub.js";

const search = new URLSearchParams(self.location.search);
const forceFp32 = search.get("f16") === "0" || search.get("f16") === "false" || search.get("fp32") === "1";
const enableRigidRef = search.get("rigid") === "1" || search.get("rigid") === "true";
const rqParam = Number(search.get("rq"));
const queryRadius = Number.isFinite(rqParam) && rqParam >= 0.008 && rqParam <= 0.05 ? rqParam : 0.02;
const bundleParam = search.get("bundle");
const bundleBaseUrl = bundleParam
  ? new URL(bundleParam, self.location.href).href
  : new URL("../../webgpu/", import.meta.url).href;

const port = new WebGpuPort({
  bundleBaseUrl,
  substeps: 5,
  iterations: 10,
  queryRadius,
  forceFp32,
  enableRigidRef,
  dropHeight: 0.25,
});

// Forward port emissions directly to the main thread with zero-copy ArrayBuffer transfers
port._emit = (data, transfer = []) => {
  self.postMessage(data, transfer);
};

self.addEventListener("message", (ev) => {
  port.postMessage(ev.data);
});
