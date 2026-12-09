const BASE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
const mod = await import(`${BASE}pyodide.mjs`);
const py = await mod.loadPyodide({ indexURL: BASE, stdout: () => {}, stderr: () => {} });
await py.loadPackage("numpy");
self.__py = py;
const loaded = new Set();
async function loadTree(tree) {
  if (loaded.has(tree)) return;
  const files = await (await fetch(`./${tree}/files.json?${Date.now()}`)).json();
  await Promise.all(files.map(async (f) => {
    const r = await fetch(`./${tree}/${f}`);
    if (!r.ok) throw new Error(`${r.status} ${tree}/${f}`);
    const full = `/${tree}/${f}`;
    py.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
    py.FS.writeFile(full, new Uint8Array(await r.arrayBuffer()));
  }));
  loaded.add(tree);
}
self.onmessage = async (ev) => {
  const { tree, script, args } = ev.data;
  try {
    await loadTree(tree);
    if (args.core) {
      const bytes = await (await fetch(`./${tree}/softcore.wasm?${Date.now()}`)).arrayBuffer();
      const { instance } = await WebAssembly.instantiate(bytes, { env: { memory: py._module.memory } });
      const stack = py._module._malloc(1 << 18);
      instance.exports.__stack_pointer.value = (stack + (1 << 18)) & ~15;
      py.registerJsModule("softcore_js", instance.exports);
    } else {
      try { py.unregisterJsModule("softcore_js"); } catch (e) {}
    }
    const src = await (await fetch(`./${script}?${Date.now()}`)).text();
    py.globals.set("BENCH_ARGS", JSON.stringify({ ...args, tree: `/${tree}` }));
    const out = py.runPython(src);
    self.postMessage({ ok: true, out: String(out) });
  } catch (e) {
    self.postMessage({ ok: false, out: String(e && e.stack || e) });
  }
};
self.postMessage({ t: "ready" });
