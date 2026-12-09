// Runs kernels of the page's build of the soft-body core (client/src/softcore.wasm) in Node, for
// tests/server/test_soft_core.py: the same calls on the same memory as the native build.
//
//   node softcore_node.mjs WASM IMAGE CALLS OUT
//
// IMAGE: the bytes of the memory (offset 0 is the null address). CALLS: JSON [[kernel, [args]]],
// each address an offset in IMAGE. OUT: the memory after the calls; OUT.json: the return values.
import { readFileSync, writeFileSync } from "node:fs";

const [wasmPath, imagePath, callsPath, outPath] = process.argv.slice(2);
const image = readFileSync(imagePath);
const calls = JSON.parse(readFileSync(callsPath, "utf8"));
const STACK = 1 << 16;
const top = (image.length + 15) & ~15;
const memory = new WebAssembly.Memory({ initial: Math.ceil((top + STACK) / 65536) + 1 });
const { instance } = await WebAssembly.instantiate(readFileSync(wasmPath), { env: { memory } });
new Uint8Array(memory.buffer).set(image, 0);
instance.exports.__stack_pointer.value = top + STACK;
const results = calls.map(([name, args]) => {
  const r = instance.exports[name](...args);
  if (r === undefined) return null;
  return Number.isNaN(r) ? "nan" : r;
});
writeFileSync(outPath, new Uint8Array(memory.buffer, 0, image.length));
writeFileSync(`${outPath}.json`, JSON.stringify(results));
