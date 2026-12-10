/**
 * His machine seen whole: after a run on his track, one smooth pan along the flight (machine-2).
 *
 * The view moves back to the launcher at a width that holds the flight's top (the trace hidden), then
 * pans from the launcher to where he came to rest. The trace of the flight draws itself as the view passes. Then
 * the Far Field's own follow takes the view back to Boop from where it is (no cut).
 *
 * No shake, no roll, no cut: each move starts and ends at rest (a smootherstep), and the zoom eases
 * with the move. Any key, click or wheel ends it at once (the follow takes over from there).
 * No DOM and no three.js here: node tests can load this file.
 */

export const TOUR = Object.freeze({
  minWidths: 1.4, // a flight shorter than this many view widths needs no pan (it is in view)
  kMax: 24, // the widest view, as a part of the play view's width
  minShare: 1 / 3, // the view holds at least this part of the flight (a long flight: a short pan)
  topRoom: 1.3, // the flight's top fits under this part of the view's height over the floor
  floorFrac: 0.2, // the floor stands this part of the view's height over the page's bottom
  startFrac: 0.3, // the launcher stands this part of the width from the left at the pan's start (the card is on the left)
  endFrac: 0.6, // and his rest place this part from the left at its end
  inS0: 1.0, // the move to the launcher (the trace hidden): this long at least,
  inPerWidth: 1.2, // and this long for each width it goes (a calm move: under 1.6 widths a second)
  inMaxS: 4.0,
  panS0: 1.2, // the pan: this long, plus panPerWidth for each width it goes
  panPerWidth: 0.8,
  panMaxS: 7.0,
  holdS: 0.5, // a short hold at the end on the whole machine
});

const smoother = (t) => {
  const u = Math.min(1, Math.max(0, t));
  return u * u * u * (u * (u * 6 - 15) + 10);
};
const lerp = (a, b, t) => a + (b - a) * t;

export class MachineTour {
  constructor() {
    this.stop();
  }

  stop() {
    this.active = false;
    this.t = 0;
    this.plan = null;
    this.revealX = Infinity;
  }

  /**
   * Plan a tour. ``trace``: SCENE.range.machine.trace ({pts: [[d, h]...], end}); ``rigX``, ``floorY``:
   * the launcher's foot and the floor in world metres; ``from``: the frame that the page shows now
   * ({cx, cy, w, h, topM}); ``home``: the play view ({w, h, topM}). False when no pan is needed.
   */
  start(trace, rigX, floorY, from, home) {
    this.stop();
    const pts = Array.isArray(trace?.pts) ? trace.pts : [];
    if (pts.length < 2 || !from || !home) return false;
    const aspect = home.h / home.w;
    let top = 0;
    let end = Number(trace.end);
    for (const [d, h] of pts) top = Math.max(top, h);
    if (!Number.isFinite(end)) end = pts[pts.length - 1][0];
    const wTop = (top * TOUR.topRoom) / aspect / (1 - TOUR.floorFrac);
    const w = Math.min(home.w * TOUR.kMax, Math.max(home.w, wTop, end * TOUR.minShare));
    const h = w * aspect;
    const cx0 = rigX + (0.5 - TOUR.startFrac) * w;
    const cx1 = Math.max(cx0, rigX + end + (0.5 - TOUR.endFrac) * w);
    const widths = (cx1 - cx0) / w;
    if (end < TOUR.minWidths * home.w) return false; // the flight fits in about one play view
    const cy = floorY + (0.5 - TOUR.floorFrac) * h;
    const topM = (Number(home.topM) || 0) * (w / home.w);
    const panS = Math.min(TOUR.panMaxS, TOUR.panS0 + TOUR.panPerWidth * widths);
    const back = Math.abs(from.cx - cx0) / (0.5 * (from.w + w));
    const inS = Math.min(TOUR.inMaxS, Math.max(TOUR.inS0, TOUR.inPerWidth * back));
    this.plan = { from: { ...from }, f0: { cx: cx0, cy, w, h, topM }, cx1, inS, panS, rigX };
    this.active = true;
    this.t = 0;
    this.revealX = rigX;
    return true;
  }

  /** The whole tour's length (s). */
  get length() {
    return this.plan ? this.plan.inS + this.plan.panS + TOUR.holdS : 0;
  }

  /** One frame: the frame to show ({cx, cy, w, h, topM}); the tour ends by itself after ``length``. */
  step(dt) {
    const p = this.plan;
    if (!this.active || !p) return null;
    this.t += Math.max(0, Math.min(0.1, dt));
    const f0 = p.f0;
    let fr;
    if (this.t < p.inS) {
      const k = smoother(this.t / p.inS);
      fr = {
        cx: lerp(p.from.cx, f0.cx, k),
        cy: lerp(p.from.cy, f0.cy, k),
        w: lerp(p.from.w, f0.w, k),
        h: lerp(p.from.h, f0.h, k),
        topM: lerp(Number(p.from.topM) || 0, f0.topM, k),
      };
      this.revealX = p.rigX;
    } else {
      const k = smoother((this.t - p.inS) / p.panS);
      fr = { ...f0, cx: lerp(f0.cx, p.cx1, k) };
      this.revealX = fr.cx + 0.5 * fr.w;
    }
    if (this.t >= this.length) {
      this.active = false;
      this.revealX = Infinity;
    }
    return fr;
  }
}
