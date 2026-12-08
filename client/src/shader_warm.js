/**
 * The first frame of a new look (the Range: its world, its light, its grade) builds its shader
 * programs before it draws. A program that a draw builds holds the page until the GPU has built it:
 * about 40 ms a program on a Windows PC at the first visit (2026-12-08: the Range's first open built
 * 69 programs and held the page 2.9 s; the browser keeps them on disk for the next visit).
 *
 * Here one frame of the look runs with each draw replaced by a request to build that draw's
 * programs (three.js compileAsync: with KHR_parallel_shader_compile the GPU builds them on its own
 * threads). The page does not stop while they build, and the screen keeps the last drawn frame.
 */

/** The longest wait for the programs (a lost GPU context never reports them ready). */
export const WARM_MAX_MS = 6000;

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
  let timer = null;
  const cap = new Promise((resolve) => {
    timer = setTimeout(resolve, WARM_MAX_MS);
  });
  return Promise.race([Promise.all(waits), cap]).then(
    () => clearTimeout(timer),
    () => clearTimeout(timer)
  );
}
