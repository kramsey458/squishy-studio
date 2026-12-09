// The compiled soft-body core in a browser: a Mac lab job (scripts/mac_job.py), headless.
//
// It serves this folder (index.html, bench_worker.js, bench_py.py) and --root (the source trees made by
// make_tree.py) on loopback, opens the page in Playwright's Chromium and runs Range flights in Pyodide, each
// one with the NumPy path and with the core (server/soft_core.py), in turns, --repeat times. For each
// flight it writes the tick times and the sums of all positions (Boop and each torn limb): the same
// sums mean the same bits. The numbers are from the machine that runs it, not from the owner's PC.
// --tree takes one tree or several (a,b: two builds of the core in turns), --modes the paths (off,on).
//
//   python tests/tools_mac/jobs/core_bench/make_tree.py . SCRATCH/cbtrees/core
//   node tests/tools_mac/jobs/core_bench/core_bench.cjs --root cbtrees --tree core --cases s5ko,s3ko,s1sling --out out/bench.json
//   node tests/tools_mac/jobs/core_bench/core_bench.cjs --root cbtrees --tree old,new --modes on --repeat 4
//   node tests/tools_mac/jobs/core_bench/core_bench.cjs --root cbtrees --tree core --cases far_hop,far_sky,far_crew,far_low --max-s 260
// The last line of each case says if each of its runs gave the same bits. Exit code 3: a case did not.
"use strict";

const { chromium } = require("playwright");
const http = require("http");
const fs = require("fs");
const path = require("path");

function arg(name, dflt) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const ROOT = path.resolve(arg("--root", "."));
const TREE = arg("--tree", "core");
const MODES = arg("--modes", "off,on").split(",").map((m) => m === "on");
// Each turn: every tree with every mode. The order turns round in each repeat.
const PAIRS = TREE.split(",").flatMap((t) => MODES.map((core) => [t, core]));
const CASES = arg("--cases", "s5ko,s3ko,s1sling").split(",");
const REPEAT = Number(arg("--repeat", "2"));
const OUT = arg("--out", "out/bench.json");
const MAX_S = Number(arg("--max-s", "30")); // the longest flight (seconds of the solver): a Far Field flight needs 260
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json",
  ".wasm": "application/wasm", ".py": "text/plain" };

// A path is looked up in --root (the trees) first, then in this folder (the page, the worker, bench_py.py).
function lookup(rel) {
  for (const base of [ROOT, __dirname]) {
    const f = path.resolve(base, rel);
    if (f.startsWith(base + path.sep) && fs.existsSync(f) && !fs.statSync(f).isDirectory()) return f;
  }
  return null;
}

function serve() {
  const srv = http.createServer((req, res) => {
    const rel = decodeURIComponent(req.url.split("?")[0]).replace(/^\/+/, "");
    const f = lookup(rel);
    if (!f) {
      res.writeHead(404);
      res.end();
      return;
    }
    res.writeHead(200, { "Content-Type": TYPES[path.extname(f)] || "application/octet-stream", "Cache-Control": "no-store" });
    fs.createReadStream(f).pipe(res);
  });
  return new Promise((resolve) => srv.listen(0, "127.0.0.1", () => resolve(srv)));
}

(async () => {
  const srv = await serve();
  const port = srv.address().port;
  const rep = { tree: TREE, cases: CASES, repeat: REPEAT, runs: [], errors: [] };
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    page.on("console", (m) => { if (m.type() === "error") rep.errors.push(m.text().slice(0, 300)); });
    page.on("pageerror", (e) => rep.errors.push(String(e).slice(0, 300)));
    await page.goto(`http://127.0.0.1:${port}/index.html`);
    await page.waitForFunction(() => window.__ready === true, null, { timeout: 300000, polling: 200 });
    rep.user_agent = await page.evaluate(() => navigator.userAgent);
    for (let r = 0; r < REPEAT; r++) {
      const order = r % 2 === 0 ? PAIRS : [...PAIRS].reverse();
      for (const c of CASES) {
        for (const [tree, core] of order) {
          const t0 = Date.now();
          const out = await page.evaluate((m) => window.runBench(m), {
            tree, script: "bench_py.py",
            args: { cases: [c], prof: false, max_s: MAX_S, wrap: true, ticks: false, core },
          });
          if (!out.ok) {
            rep.errors.push(`${tree} ${c} core=${core}: ${String(out.out).slice(-1500)}`);
            console.log(tree, c, core, "ERROR");
            continue;
          }
          const res = JSON.parse(out.out)[0];
          res.repeat = r;
          res.core_asked = core;
          res.tree = tree;
          rep.runs.push(res);
          console.log(JSON.stringify({ tree, case: c, core: res.core, pos_sum: res.pos_sum, limb_sum: res.limb_sum, result: res.result,
            dist: res.dist, ticks: res.ticks, bits: res.bits ? res.bits.join(" ") : undefined,
            launch20: res.launch20_mean, mean: res.mean, rt_worst_1s: res.rt_worst_1s, wall_s: (Date.now() - t0) / 1000 }));
          fs.mkdirSync(path.dirname(OUT), { recursive: true });
          fs.writeFileSync(OUT, JSON.stringify(rep, null, 1));
        }
      }
    }
  } finally {
    await browser.close();
    srv.close();
  }
  // The same bits: each run of a case has the same sums and the same hashes, with the core and without it
  rep.same = {};
  for (const c of CASES) {
    const keys = new Set(rep.runs.filter((r) => r.case === c).map((r) => JSON.stringify([r.pos_sum, r.limb_sum, r.bits || null, r.result, r.dist])));
    rep.same[c] = keys.size === 1;
    console.log(c, keys.size === 1 ? "SAME BITS in each run" : `DIFFERENT: ${keys.size} results`);
  }
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(rep, null, 1));
  process.exit(rep.errors.length ? 1 : Object.values(rep.same).every(Boolean) ? 0 : 3);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
