/**
 * A static HTTP/2 server like GitHub Pages, for the perf check (tests/e2e/perf_check.py): HTTP/2
 * over TLS (many requests at once on one connection), a delay before each response (the time of a
 * request to the live page), gzip for text, and Cache-Control max-age=600.
 *
 *   node tests/e2e/perf_server.mjs ROOT PORT CERT KEY [DELAY_MS]
 *
 * Prints "ready" when it listens. The certificate is a self-signed one for 127.0.0.1 (the check
 * makes it with openssl and starts Chrome with --ignore-certificate-errors).
 */
import fs from "node:fs";
import http2 from "node:http2";
import path from "node:path";
import zlib from "node:zlib";

const [root, port, certPath, keyPath, delayArg] = process.argv.slice(2);
const delayMs = Number(delayArg ?? 250);
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json",
  ".py": "text/x-python; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".bin": "application/octet-stream",
  ".npz": "application/octet-stream",
  ".wasm": "application/wasm",
};
const TEXT = new Set([".html", ".js", ".mjs", ".css", ".json", ".py", ".svg"]);
const base = path.resolve(root);

const server = http2.createSecureServer({ cert: fs.readFileSync(certPath), key: fs.readFileSync(keyPath) });
server.on("stream", (stream, headers) => {
  let rel = decodeURIComponent(String(headers[":path"] || "/").split("?")[0]);
  if (rel.endsWith("/")) rel += "index.html";
  const file = path.resolve(base, "." + rel);
  setTimeout(() => {
    if (stream.destroyed) return;
    if (!file.startsWith(base) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      stream.respond({ ":status": 404 });
      stream.end();
      return;
    }
    const ext = path.extname(file).toLowerCase();
    let body = fs.readFileSync(file);
    const head = {
      ":status": 200,
      "content-type": TYPES[ext] || "application/octet-stream",
      "cache-control": "max-age=600",
      "access-control-allow-origin": "*",
    };
    if (TEXT.has(ext) && /\bgzip\b/.test(String(headers["accept-encoding"] || ""))) {
      body = zlib.gzipSync(body, { level: 6 });
      head["content-encoding"] = "gzip";
    }
    stream.respond(head);
    stream.end(body);
  }, delayMs);
});
server.listen(Number(port), "127.0.0.1", () => console.log("ready"));
