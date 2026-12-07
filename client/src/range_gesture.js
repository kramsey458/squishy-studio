/**
 * The one-finger flight controls of the Range (docs/GAME.md §11.3), as a pure state machine.
 *
 * - Hold = spread (glide). Let go = tuck (dive).
 * - A tap (press and let go in under TAP_MAX_MS) = a puff, once the puff is open.
 * - A tap never changes the pose: while puffs are open, a press becomes a hold only after
 *   TAP_MAX_MS. Before the puff opens, a press spreads at once (no wait).
 * - Fingers and the keyboard share it: the pose is spread while any press is a hold.
 *
 * Each call returns a list of actions: "spread", "tuck", "puff".
 */
export const TAP_MAX_MS = 250;

export class FlightGesture {
  constructor() {
    this.presses = new Map(); // id -> {t, hold}
    this.spread = false;
  }

  reset() {
    this.presses.clear();
    this.spread = false;
  }

  _holds() {
    for (const p of this.presses.values()) if (p.hold) return true;
    return false;
  }

  _pose(out) {
    const want = this._holds();
    if (want !== this.spread) {
      this.spread = want;
      out.push(want ? "spread" : "tuck");
    }
    return out;
  }

  /** A finger (or key) goes down at time t (ms). puffOpen: the kit has puffs. */
  press(id, t, puffOpen) {
    if (this.presses.has(id)) return [];
    this.presses.set(id, { t, hold: !puffOpen });
    return this._pose([]);
  }

  /** Call every frame: a press longer than a tap becomes a hold. */
  tick(t) {
    for (const p of this.presses.values()) {
      if (!p.hold && t - p.t >= TAP_MAX_MS) p.hold = true;
    }
    return this._pose([]);
  }

  /** A finger (or key) goes up at time t (ms). */
  release(id, t, puffOpen) {
    const p = this.presses.get(id);
    if (!p) return [];
    this.presses.delete(id);
    const out = [];
    if (!p.hold && puffOpen && t - p.t < TAP_MAX_MS) out.push("puff");
    return this._pose(out);
  }
}
