/**
 * The first frame of a new look (the Range: its world, its light, its grade) builds its shader
 * programs before it draws. A program that a draw builds holds the page until the GPU has built it:
 * about 40 ms a program on a Windows PC at the first visit (2026-12-08: the Range's first open built
 * 69 programs and held the page 2.9 s; the browser keeps them on disk for the next visit).
 *
 * Here one frame of the look runs with each draw replaced by a request to build that draw's
 * programs (three.js compileAsync: with KHR_parallel_shader_compile the GPU builds them on its own
 * threads). The page does not stop while they build, and the screen keeps the last drawn frame.
 *
 * A built program still reads its logs, its link status and each uniform and attribute back from the
 * GPU at its first use (three.js WebGLProgram getUniforms and getAttributes), each by a call that
 * waits for the GPU process. Measured 2026-12-09 (a Chrome trace of the Range's open): 52 programs,
 * 644 getProgramParameter and 104 getShaderParameter calls, one frame of 77 ms. After that frame
 * the swap chain's Present held the next frames for 10 to 14 ms each (a row of 2-frame frames). So
 * the warm also reads the new programs back, a few in each frame (TOUCH_BUDGET_MS), before it ends.
 */

/** The longest wait for the programs (a lost GPU context never reports them ready). */
export const WARM_MAX_MS = 6000;

/** The time in each frame for the first-use readback (about one program: a frame at 164 Hz has 6.1 ms). */
export const TOUCH_BUDGET_MS = 1;

const nextFrame = (fn) =>
  typeof requestAnimationFrame === "function" ? requestAnimationFrame(fn) : setTimeout(fn, 0);

/**
 * Read back each program of ``list`` (its first use), at most TOUCH_BUDGET_MS in each frame.
 * A program that the renderer has dropped in the meantime is skipped.
 */
export function touchPrograms(renderer, list) {
  return new Promise((resolve) => {
    let i = 0;
    const step = () => {
      const t0 = performance.now();
      const live = renderer.info?.programs;
      while (i < list.length && performance.now() - t0 < TOUCH_BUDGET_MS) {
        const p = list[i++];
        if (typeof p?.getUniforms !== "function" || (Array.isArray(live) && !live.includes(p))) continue;
        try {
          p.getUniforms();
          p.getAttributes?.();
        } catch (_e) {
          // a lost context: the draw finds it
        }
      }
      if (i < list.length) nextFrame(step);
      else resolve();
    };
    nextFrame(step);
  });
}

/**
 * Run ``drawFrame`` with ``renderer.render`` replaced by ``renderer.compileAsync``.
 * Returns a promise that settles when the new programs are ready (or after WARM_MAX_MS), or null
 * when the frame needs no new program or the GPU cannot build them in the background: then draw
 * at once.
 */
export function warmFrame(renderer, drawFrame) {
  if (!renderer?.extensions?.has?.("KHR_parallel_shader_compile")) return null;
  const programs = renderer.info?.programs;
  if (!Array.isArray(programs)) return null;
  const before = programs.length;
  const draw = renderer.render;
  const waits = [];
  renderer.render = (scene, camera) => {
    waits.push(renderer.compileAsync(scene, camera));
  };
  try {
    drawFrame();
  } finally {
    renderer.render = draw;
  }
  if (renderer.info.programs.length === before) return null;
  const fresh = renderer.info.programs.slice(before);
  let timer = null;
  const cap = new Promise((resolve) => {
    timer = setTimeout(resolve, WARM_MAX_MS);
  });
  const built = Promise.all(waits).then(
    () => touchPrograms(renderer, fresh),
    () => undefined
  );
  return Promise.race([built, cap]).then(
    () => clearTimeout(timer),
    () => clearTimeout(timer)
  );
}
