/**
 * Physical Lung-Volume & Neck-Pinch Vocal-Tract Coupling (C6).
 *
 * Pure zero-DOM ES module providing:
 *   1. `VocalTractAnatomy`: computes Boop's enclosed torso volume V_torso(t) via
 *      signed-tetrahedron divergence sum with seam-centroid caps, rotation-invariant
 *      neck cross-sectional area A_neck(t), and head-torso piece connectivity —
 *      directly from protocol v1 `SNAPSHOT.pos` + `TOPOLOGY`.
 *   2. `VocalTractDSP`: zero-allocation 3-formant parallel coupled-form vocal-tract
 *      synthesiser driven by real lung airflow (-dV/dt) and neck constriction:
 *        - Belly squeeze -> pitched squeak / balloon wheeze
 *        - Neck pinch    -> upward formant & pitch shift (rho_neck^-0.45 / -0.55)
 *        - Heavy slam    -> low chesty grunt
 *        - Head torn off -> instant airflow cutoff with a brief detached gasp
 *   3. `VocalTractController`: combines anatomy + DSP with offline render helper.
 */

const PART_HEAD = 0;
const PART_TORSO = 1;
const PARKED_PIECE = 0xffff;

function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

function finiteOr(x, fallback) {
  return Number.isFinite(x) ? x : fallback;
}

/**
 * Pure anatomy estimator built once per topology epoch, then evaluated
 * allocation-free every frame from `SNAPSHOT.pos` and `TOPOLOGY.piece`.
 */
export class VocalTractAnatomy {
  constructor() {
    this.ready = false;
    this.bodyId = 0;

    /** @type {Uint32Array} Flat [a0,b0,c0, ...] torso surface triangles */
    this.torsoTris = new Uint32Array(0);
    this.nTorsoTris = 0;

    /**
     * Boundary seam caps for open ports of the torso submesh (neck, pelvis, arms).
     * Each cap stores its unique ring vertices (to compute the live seam centroid)
     * and directed boundary edges [e0, e1, ...] wound consistently with torsoTris.
     * @type {Array<{ partOther: number, verts: Uint32Array, edges: Uint32Array }>}
     */
    this.seamCaps = [];

    /** @type {Uint32Array} Surface vertices along the head-torso neck ring */
    this.neckVerts = new Uint32Array(0);
    /** @type {Uint32Array} Sample vertices for head centroid & connectivity */
    this.headVerts = new Uint32Array(0);
    /** @type {Uint32Array} Sample vertices for torso centroid & connectivity */
    this.torsoVerts = new Uint32Array(0);

    this.restVolume = 0.00143; // ~1.43 L default fallback
    this.restNeckArea = 0.00598; // ~59.8 cm^2 default fallback
    this.restNeckDist = 0.12;

    // Live state
    this.prevVolume = 0;
    this.hasPrev = false;
    this.wasIntact = true;
    this.smoothedCompRate = 0;
    this.gruntHoldTimer = 0;
    this.gruntStrength = 0;
    this.gaspTimer = 0;
    this.lastAirflow = 0;

    // Pre-allocated scratch arrays (zero GC per frame)
    this._torsoCenter = new Float64Array(3);
    this._headCenter = new Float64Array(3);
    this._neckCenter = new Float64Array(3);
    this._capCenter = new Float64Array(3);
    this._axis = new Float64Array(3);
    this._out = {
      volume: 0,
      volumeRatio: 1,
      compressionRate: 0,
      neckArea: 0,
      neckAreaRatio: 1,
      intact: true,
      airflow: 0,
      squeakLevel: 0,
      gruntLevel: 0,
      gaspLevel: 0,
      detachedJustNow: false,
    };
  }

  /**
   * Build torso/neck topology caches from protocol TOPOLOGY arrays.
   *
   * @param {{
   *   tri: Uint32Array | Int32Array | number[],
   *   restPos: Float32Array | Float64Array | number[],
   *   part: Uint8Array | Int8Array | number[],
   *   piece?: Uint16Array | number[],
   *   triMaterial?: Uint8Array | number[],
   *   body?: Uint8Array | number[],
   *   nTris?: number,
   *   nVerts?: number,
   *   bodyId?: number,
   * }} topo
   */
  buildFromTopology(topo) {
    const tri = topo.tri;
    const restPos = topo.restPos;
    const part = topo.part;
    const triMat = topo.triMaterial || null;
    const bodyArr = topo.body || null;
    const bodyId = topo.bodyId ?? 0;
    const nTris = topo.nTris ?? Math.floor(tri.length / 3);
    const nVerts = topo.nVerts ?? Math.floor(restPos.length / 3);

    this.bodyId = bodyId;

    const torsoTriList = [];
    const neckVertSet = new Set();
    const headVertSet = new Set();
    const torsoVertSet = new Set();

    // Directed edge map for torso triangles: key = "u,v" -> count
    const dirEdgeCount = new Map();
    const triNeighborPart = new Map(); // undirected edge -> neighbor non-torso part

    for (let t = 0; t < nTris; t++) {
      if (triMat && triMat[t] === 2) continue; // hidden
      const a = tri[t * 3];
      const b = tri[t * 3 + 1];
      const c = tri[t * 3 + 2];
      if (a >= nVerts || b >= nVerts || c >= nVerts) continue;
      if (bodyArr && (bodyArr[a] !== bodyId || bodyArr[b] !== bodyId || bodyArr[c] !== bodyId)) {
        continue;
      }

      const pa = part[a];
      const pb = part[b];
      const pc = part[c];

      if (pa === PART_HEAD) headVertSet.add(a);
      if (pb === PART_HEAD) headVertSet.add(b);
      if (pc === PART_HEAD) headVertSet.add(c);
      if (pa === PART_TORSO) torsoVertSet.add(a);
      if (pb === PART_TORSO) torsoVertSet.add(b);
      if (pc === PART_TORSO) torsoVertSet.add(c);

      const hasHead = pa === PART_HEAD || pb === PART_HEAD || pc === PART_HEAD;
      const hasTorso = pa === PART_TORSO || pb === PART_TORSO || pc === PART_TORSO;
      if (hasHead && hasTorso) {
        neckVertSet.add(a);
        neckVertSet.add(b);
        neckVertSet.add(c);
      }

      const torsoCount = (pa === PART_TORSO ? 1 : 0) + (pb === PART_TORSO ? 1 : 0) + (pc === PART_TORSO ? 1 : 0);
      if (torsoCount >= 2) {
        torsoTriList.push(a, b, c);
        const edges = [
          [a, b],
          [b, c],
          [c, a],
        ];
        for (let k = 0; k < 3; k++) {
          const u = edges[k][0];
          const v = edges[k][1];
          const key = `${u},${v}`;
          dirEdgeCount.set(key, (dirEdgeCount.get(key) || 0) + 1);
        }
      } else if (hasTorso) {
        // Non-torso triangle touching torso: record neighbor part for its edges
        const otherPart = pa !== PART_TORSO ? pa : pb !== PART_TORSO ? pb : pc;
        const pairs = [
          [a, b],
          [b, c],
          [c, a],
        ];
        for (let k = 0; k < 3; k++) {
          const u = Math.min(pairs[k][0], pairs[k][1]);
          const v = Math.max(pairs[k][0], pairs[k][1]);
          triNeighborPart.set(`${u},${v}`, otherPart);
        }
      }
    }

    this.torsoTris = Uint32Array.from(torsoTriList);
    this.nTorsoTris = Math.floor(torsoTriList.length / 3);
    this.neckVerts = Uint32Array.from(neckVertSet);
    this.headVerts = Uint32Array.from(headVertSet);
    this.torsoVerts = Uint32Array.from(torsoVertSet);

    // Extract open boundary edges of torso submesh: directed (u, v) whose reverse (v, u) is absent.
    // A cap triangle (v, u, capCenter) closes the outward-wound surface consistently!
    const capsByPart = new Map();
    for (const [key, cnt] of dirEdgeCount.entries()) {
      if (cnt <= 0) continue;
      const comma = key.indexOf(",");
      const u = Number(key.slice(0, comma));
      const v = Number(key.slice(comma + 1));
      if (dirEdgeCount.has(`${v},${u}`)) continue; // interior edge
      const uMin = Math.min(u, v);
      const uMax = Math.max(u, v);
      let other = triNeighborPart.get(`${uMin},${uMax}`);
      if (other === undefined) {
        other = part[u] !== PART_TORSO ? part[u] : part[v] !== PART_TORSO ? part[v] : 255;
      }
      if (!capsByPart.has(other)) {
        capsByPart.set(other, { vertSet: new Set(), edges: [] });
      }
      const entry = capsByPart.get(other);
      entry.vertSet.add(u);
      entry.vertSet.add(v);
      // Reverse edge orientation (v -> u -> center) preserves outward normal on the cap
      entry.edges.push(v, u);
    }

    this.seamCaps = [];
    for (const [otherPart, entry] of capsByPart.entries()) {
      this.seamCaps.push({
        partOther: otherPart,
        verts: Uint32Array.from(entry.vertSet),
        edges: Uint32Array.from(entry.edges),
      });
    }

    // Measure rest-pose reference volume and neck area
    this.restVolume = Math.max(1e-6, this._computeClosedTorsoVolume(restPos));
    this.restNeckArea = Math.max(1e-6, this._computeNeckArea(restPos));
    this._computeCentroid(restPos, this.headVerts, this._headCenter);
    this._computeCentroid(restPos, this.torsoVerts, this._torsoCenter);
    this.restNeckDist = Math.max(
      0.03,
      Math.hypot(
        this._headCenter[0] - this._torsoCenter[0],
        this._headCenter[1] - this._torsoCenter[1],
        this._headCenter[2] - this._torsoCenter[2]
      )
    );

    this.prevVolume = this.restVolume;
    this.hasPrev = false;
    this.wasIntact = true;
    this.smoothedCompRate = 0;
    this.gruntHoldTimer = 0;
    this.gruntStrength = 0;
    this.gaspTimer = 0;
    this.lastAirflow = 0;
    this.ready = this.nTorsoTris > 0;
    return {
      nTorsoTris: this.nTorsoTris,
      nNeckVerts: this.neckVerts.length,
      nSeamCaps: this.seamCaps.length,
      restVolume: this.restVolume,
      restNeckArea: this.restNeckArea,
    };
  }

  _computeCentroid(pos, vertList, out3) {
    const n = vertList.length;
    if (n === 0) {
      out3[0] = 0;
      out3[1] = 0;
      out3[2] = 0;
      return;
    }
    let sx = 0;
    let sy = 0;
    let sz = 0;
    for (let i = 0; i < n; i++) {
      const o = vertList[i] * 3;
      sx += pos[o];
      sy += pos[o + 1];
      sz += pos[o + 2];
    }
    const inv = 1.0 / n;
    out3[0] = sx * inv;
    out3[1] = sy * inv;
    out3[2] = sz * inv;
  }

  /**
   * Exact signed-tetrahedron divergence volume of the capped torso surface
   * shifted to the torso centroid (translation & rotation invariant, zero GC).
   */
  _computeClosedTorsoVolume(pos) {
    if (this.nTorsoTris === 0) return this.restVolume;
    const tc = this._torsoCenter;
    this._computeCentroid(pos, this.torsoVerts, tc);
    const ox = tc[0];
    const oy = tc[1];
    const oz = tc[2];

    let sum6 = 0.0;
    const tris = this.torsoTris;
    const len = tris.length;
    for (let i = 0; i < len; i += 3) {
      const ia = tris[i] * 3;
      const ib = tris[i + 1] * 3;
      const ic = tris[i + 2] * 3;
      const ax = pos[ia] - ox;
      const ay = pos[ia + 1] - oy;
      const az = pos[ia + 2] - oz;
      const bx = pos[ib] - ox;
      const by = pos[ib + 1] - oy;
      const bz = pos[ib + 2] - oz;
      const cx = pos[ic] - ox;
      const cy = pos[ic + 1] - oy;
      const cz = pos[ic + 2] - oz;
      // a . (b x c)
      sum6 +=
        ax * (by * cz - bz * cy) +
        ay * (bz * cx - bx * cz) +
        az * (bx * cy - by * cx);
    }

    // Add seam-centroid fan caps so open neck/pelvis/arm ports close accurately
    const cc = this._capCenter;
    for (let s = 0; s < this.seamCaps.length; s++) {
      const cap = this.seamCaps[s];
      this._computeCentroid(pos, cap.verts, cc);
      const cx = cc[0] - ox;
      const cy = cc[1] - oy;
      const cz = cc[2] - oz;
      const edges = cap.edges;
      for (let e = 0; e < edges.length; e += 2) {
        const ia = edges[e] * 3;
        const ib = edges[e + 1] * 3;
        const ax = pos[ia] - ox;
        const ay = pos[ia + 1] - oy;
        const az = pos[ia + 2] - oz;
        const bx = pos[ib] - ox;
        const by = pos[ib + 1] - oy;
        const bz = pos[ib + 2] - oz;
        sum6 +=
          ax * (by * cz - bz * cy) +
          ay * (bz * cx - bx * cz) +
          az * (bx * cy - by * cx);
      }
    }

    return Math.abs(sum6) / 6.0;
  }

  /**
   * Rotation-invariant neck cross-sectional area estimated from mean squared
   * radial distance of neck-seam vertices perpendicular to the torso->head axis.
   */
  _computeNeckArea(pos) {
    const n = this.neckVerts.length;
    if (n < 3) return this.restNeckArea;

    const nc = this._neckCenter;
    this._computeCentroid(pos, this.neckVerts, nc);
    this._computeCentroid(pos, this.headVerts, this._headCenter);
    this._computeCentroid(pos, this.torsoVerts, this._torsoCenter);

    let ax = this._headCenter[0] - this._torsoCenter[0];
    let ay = this._headCenter[1] - this._torsoCenter[1];
    let az = this._headCenter[2] - this._torsoCenter[2];
    const aLen = Math.hypot(ax, ay, az);
    if (aLen > 1e-5) {
      ax /= aLen;
      ay /= aLen;
      az /= aLen;
    } else {
      ax = 0;
      ay = 1;
      az = 0;
    }

    let sumR2 = 0.0;
    for (let i = 0; i < n; i++) {
      const o = this.neckVerts[i] * 3;
      const dx = pos[o] - nc[0];
      const dy = pos[o + 1] - nc[1];
      const dz = pos[o + 2] - nc[2];
      const proj = dx * ax + dy * ay + dz * az;
      const px = dx - proj * ax;
      const py = dy - proj * ay;
      const pz = dz - proj * az;
      sumR2 += px * px + py * py + pz * pz;
    }
    const meanR2 = sumR2 / n;
    return Math.PI * meanR2;
  }

  /** Check whether head and torso still share a single connected non-parked piece ID. */
  _isHeadAttached(piece) {
    if (!piece || this.headVerts.length === 0 || this.torsoVerts.length === 0) return true;
    const hp = piece[this.headVerts[0]];
    const tp = piece[this.torsoVerts[0]];
    if (hp === PARKED_PIECE || tp === PARKED_PIECE) return false;
    return hp === tp;
  }

  /**
   * Measure one snapshot frame and derive vocal-tract control parameters.
   * Zero heap allocations.
   *
   * @param {Float32Array | Float64Array} pos Current surface positions
   * @param {Uint16Array | null} piece Current per-vertex piece IDs
   * @param {number} dt Elapsed seconds since previous frame
   * @param {boolean} [discontinuity=false] True on SNAP_FLAG.DISCONTINUITY
   */
  measureFrame(pos, piece, dt, discontinuity = false) {
    const out = this._out;
    const safeDt = clamp(finiteOr(dt, 1 / 60), 1e-4, 0.1);
    const vol = this._computeClosedTorsoVolume(pos);
    const neckArea = this._computeNeckArea(pos);
    const intact = this._isHeadAttached(piece);

    const volRatio = clamp(vol / this.restVolume, 0.2, 2.5);
    const neckRatio = clamp(neckArea / this.restNeckArea, 0.22, 2.2);

    let compRate = 0;
    if (this.hasPrev && !discontinuity) {
      // Normalized volume compression rate (-dV/dt / V0), units: s^-1
      const rawRate = -(vol - this.prevVolume) / (this.restVolume * safeDt);
      const alpha = 1.0 - Math.exp(-safeDt / 0.025);
      this.smoothedCompRate += (rawRate - this.smoothedCompRate) * alpha;
      compRate = rawRate;
    } else {
      this.smoothedCompRate = 0;
    }
    this.prevVolume = vol;
    this.hasPrev = true;

    const detachedJustNow = this.wasIntact && !intact && !discontinuity;
    this.wasIntact = intact;
    if (detachedJustNow) {
      this.gaspTimer = 0.095;
      this.gruntHoldTimer = 0;
      this.gruntStrength = 0;
    }
    if (discontinuity) {
      this.gaspTimer = 0;
      this.gruntHoldTimer = 0;
      this.gruntStrength = 0;
    }

    let airflow = 0;
    let squeakLevel = 0;
    let gruntLevel = 0;
    let gaspLevel = 0;

    if (!intact) {
      // Head separated from lungs -> sustained airflow cuts off immediately; brief gasp decays
      if (this.gaspTimer > 0) {
        gaspLevel = clamp(this.gaspTimer / 0.095, 0, 1) * 0.75;
        this.gaspTimer = Math.max(0, this.gaspTimer - safeDt);
      }
      airflow = 0;
    } else {
      // Positive compression pushes air out of the torso through the neck
      const posRate = Math.max(0, compRate);
      const smoothPos = Math.max(0, this.smoothedCompRate);
      const effectiveRate = Math.max(posRate * 0.65 + smoothPos * 0.35, smoothPos);

      // Sharp impulsive compression (> 2.4 /s) triggers a low chesty slam grunt
      if (posRate >= 2.4) {
        const gStr = clamp((posRate - 2.2) / 5.5, 0.25, 1.0);
        if (gStr >= this.gruntStrength || this.gruntHoldTimer <= 0.02) {
          this.gruntStrength = Math.max(this.gruntStrength, gStr);
          this.gruntHoldTimer = 0.16;
        }
      }

      if (this.gruntHoldTimer > 0) {
        gruntLevel = this.gruntStrength * clamp(this.gruntHoldTimer / 0.16, 0, 1);
        this.gruntHoldTimer = Math.max(0, this.gruntHoldTimer - safeDt);
        this.gruntStrength *= Math.exp(-safeDt / 0.22);
      }

      // Sustained moderate squeeze drives the pitched squeak / balloon wheeze;
      // during a heavy slam grunt, suppress squeak so the chesty grunt owns the voice.
      if (effectiveRate > 0.08) {
        airflow = clamp((effectiveRate - 0.08) / 2.2, 0, 1.0);
        squeakLevel = gruntLevel > 0.18 ? airflow * 0.04 : airflow * (1.0 - gruntLevel * 4.0);
        if (squeakLevel < 0) squeakLevel = 0;
      }

      // Rapid rebound expansion after deep squash creates a soft inhale gasp
      if (this.smoothedCompRate < -0.55 && volRatio < 0.96) {
        gaspLevel = clamp((-this.smoothedCompRate - 0.55) / 2.2, 0, 0.55);
      }
    }

    this.lastAirflow = airflow;

    out.volume = vol;
    out.volumeRatio = volRatio;
    out.compressionRate = compRate;
    out.neckArea = neckArea;
    out.neckAreaRatio = neckRatio;
    out.intact = intact;
    out.airflow = airflow;
    out.squeakLevel = squeakLevel;
    out.gruntLevel = gruntLevel;
    out.gaspLevel = gaspLevel;
    out.detachedJustNow = detachedJustNow;
    return out;
  }

  /**
   * Inject a physical chesty slam grunt impulse on a heavy protocol IMPACT event
   * when head and torso are still intact (handles brief stiff-floor slams even if
   * volume compression peaked between snapshots).
   * @param {{ magnitude?: number, param?: number, body?: number }} ev
   */
  onImpact(ev) {
    if (!this.ready || !this.wasIntact || !ev) return false;
    if (ev.body !== undefined && ev.body !== 0xff && ev.body !== this.bodyId) return false;
    const imp = Math.max(0, finiteOr(ev.magnitude, 0));
    const spd = Math.max(0, finiteOr(ev.param, 0));
    if (imp < 1.8 && spd < 3.6) return false;
    const gStr = clamp((imp - 1.4) / 5.5 + Math.max(0, spd - 3.0) * 0.06, 0.28, 1.0);
    if (gStr >= this.gruntStrength || this.gruntHoldTimer <= 0.03) {
      this.gruntStrength = Math.max(this.gruntStrength, gStr);
      this.gruntHoldTimer = Math.max(this.gruntHoldTimer, 0.16);
      return true;
    }
    return false;
  }
}

/**
 * Zero-allocation 3-formant coupled-form vocal-tract DSP core.
 * Runs identically in AudioWorklet or offline in Node.
 */
export class VocalTractDSP {
  /**
   * @param {number} [sampleRate=48000]
   */
  constructor(sampleRate = 48000) {
    this.sampleRate = Math.max(8000, finiteOr(sampleRate, 48000));
    this.invSampleRate = 1.0 / this.sampleRate;

    // Target control inputs (set per physics frame)
    this.targetSqueak = 0.0;
    this.targetGrunt = 0.0;
    this.targetGasp = 0.0;
    this.targetNeckRatio = 1.0;
    this.wobbleMod = 0.0;
    this.pan = 0.0;
    this.masterGain = 0.85;
    this.limiterCeiling = 0.88;

    // Smoothed audio-rate control states
    this._squeak = 0.0;
    this._grunt = 0.0;
    this._gasp = 0.0;
    this._neckRatio = 1.0;

    // Glottal/reed oscillator phase & deterministic PRNG state
    this._phase = 0.0;
    this._rng = 0x13579bdf;
    this._breathLp = 0.0;
    this._breathHp = 0.0;
    this._breathPrev = 0.0;

    // 3 parallel coupled-form formant resonators
    this._fx = new Float32Array(3);
    this._fy = new Float32Array(3);
    this._fc = new Float32Array(3);
    this._fs = new Float32Array(3);
    this._fg = new Float32Array(3);

    // DC blocker
    this._dcPrevIn = 0.0;
    this._dcPrevOut = 0.0;
  }

  reset() {
    this.targetSqueak = 0;
    this.targetGrunt = 0;
    this.targetGasp = 0;
    this.targetNeckRatio = 1.0;
    this._squeak = 0;
    this._grunt = 0;
    this._gasp = 0;
    this._neckRatio = 1.0;
    this._phase = 0;
    this._fx.fill(0);
    this._fy.fill(0);
    this._breathLp = 0;
    this._breathHp = 0;
    this._breathPrev = 0;
    this._dcPrevIn = 0;
    this._dcPrevOut = 0;
  }

  /**
   * Apply control output from `VocalTractAnatomy.measureFrame()`.
   * @param {{ squeakLevel?: number, gruntLevel?: number, gaspLevel?: number, neckAreaRatio?: number, wobbleMod?: number, pan?: number }} ctrl
   */
  setControl(ctrl) {
    if (ctrl.squeakLevel !== undefined) this.targetSqueak = clamp(finiteOr(ctrl.squeakLevel, 0), 0, 1);
    if (ctrl.gruntLevel !== undefined) this.targetGrunt = clamp(finiteOr(ctrl.gruntLevel, 0), 0, 1);
    if (ctrl.gaspLevel !== undefined) this.targetGasp = clamp(finiteOr(ctrl.gaspLevel, 0), 0, 1);
    if (ctrl.neckAreaRatio !== undefined) {
      this.targetNeckRatio = clamp(finiteOr(ctrl.neckAreaRatio, 1.0), 0.22, 2.2);
    }
    if (ctrl.wobbleMod !== undefined) this.wobbleMod = clamp(finiteOr(ctrl.wobbleMod, 0), -1, 1);
    if (ctrl.pan !== undefined) this.pan = clamp(finiteOr(ctrl.pan, 0), -1, 1);
  }

  /**
   * Render `numFrames` stereo samples into pre-allocated `outL` and `outR`.
   * Zero heap allocations.
   *
   * @param {Float32Array} outL
   * @param {Float32Array} outR
   * @param {number} [numFrames=outL.length]
   */
  processBlock(outL, outR, numFrames = outL.length) {
    const sr = this.sampleRate;
    const invSr = this.invSampleRate;
    const maxF = 0.42 * sr;

    // Smooth control states once per quantum (dt ~ 2.67 ms at 128 samples)
    const blockDt = numFrames * invSr;
    const atk = 1.0 - Math.exp(-blockDt / 0.008);
    const rel = 1.0 - Math.exp(-blockDt / 0.032);

    this._squeak += (this.targetSqueak - this._squeak) * (this.targetSqueak > this._squeak ? atk : rel);
    this._grunt += (this.targetGrunt - this._grunt) * (this.targetGrunt > this._grunt ? atk : rel);
    this._gasp += (this.targetGasp - this._gasp) * (this.targetGasp > this._gasp ? atk : rel);
    this._neckRatio += (this.targetNeckRatio - this._neckRatio) * (1.0 - Math.exp(-blockDt / 0.015));

    const sq = this._squeak;
    const gr = this._grunt;
    const ga = this._gasp;
    const neckR = clamp(this._neckRatio, 0.22, 2.2);

    // Compute formant blend between squeak (bright pinched balloon) and grunt (low chesty vowel)
    const voicedTotal = sq + gr + 1e-6;
    const gruntShare = clamp(gr / voicedTotal, 0, 1);
    const neckShift = Math.pow(neckR, -0.45);
    const pitchNeckShift = Math.pow(neckR, -0.55);

    // Formant targets (Hz):
    // Squeak: F1=560, F2=1880, F3=2850 shifted by neck constriction
    // Grunt:  F1=300, F2=760,  F3=1950 (dark chesty resonance)
    const f1 = clamp((560.0 * (1.0 - gruntShare) + 300.0 * gruntShare) * neckShift, 180.0, maxF);
    const f2 = clamp((1880.0 * (1.0 - gruntShare) + 760.0 * gruntShare) * neckShift, 420.0, maxF);
    const f3 = clamp((2850.0 * (1.0 - gruntShare) + 1950.0 * gruntShare) * Math.sqrt(neckShift), 900.0, maxF);

    const q1 = 6.5 * (1.0 - gruntShare) + 4.2 * gruntShare;
    const q2 = 9.5 * (1.0 - gruntShare) + 5.0 * gruntShare;
    const q3 = 11.0 * (1.0 - gruntShare) + 6.0 * gruntShare;

    const freqs = [f1, f2, f3];
    const qs = [q1, q2, q3];
    this._fg[0] = 0.58;
    this._fg[1] = 0.36 * (1.0 - 0.35 * gruntShare);
    this._fg[2] = 0.18 * (1.0 - 0.55 * gruntShare);

    for (let k = 0; k < 3; k++) {
      const fk = freqs[k];
      const qk = qs[k];
      const r = Math.exp((-Math.PI * fk * invSr) / qk);
      const w = 2.0 * Math.PI * fk * invSr;
      this._fc[k] = r * Math.cos(w);
      this._fs[k] = r * Math.sin(w);
    }

    // Fundamental glottal/reed pitch:
    // Squeak ~ 420..760 Hz rising with pinch & pressure; Grunt ~ 125..175 Hz
    const squeakF0 = (420.0 + 210.0 * sq) * pitchNeckShift;
    const gruntF0 = 125.0 + 48.0 * gr;
    const wobPitch = 1.0 + 0.06 * this.wobbleMod;
    const f0 = clamp((squeakF0 * (1.0 - gruntShare) + gruntF0 * gruntShare) * wobPitch, 75.0, 2200.0);
    const dPhase = 2.0 * Math.PI * f0 * invSr;

    // Excitation gains
    const voicedAmp = clamp(sq * 0.58 + gr * 0.72, 0, 1.0);
    const breathAmp = clamp(sq * (0.14 + 0.16 * Math.max(0, 1.0 - neckR)) + ga * 0.65 + gr * 0.08, 0, 0.85);
    const glottalDrive = 1.65 + 1.4 * gruntShare + 0.9 * sq;

    const angle = (this.pan + 1.0) * (Math.PI * 0.25);
    const panL = Math.cos(angle) * this.masterGain;
    const panR = Math.sin(angle) * this.masterGain;
    const ceil = this.limiterCeiling;
    const invCeil = 1.0 / ceil;

    const fx = this._fx;
    const fy = this._fy;
    const fc0 = this._fc[0];
    const fs0 = this._fs[0];
    const fc1 = this._fc[1];
    const fs1 = this._fs[1];
    const fc2 = this._fc[2];
    const fs2 = this._fs[2];
    const fg0 = this._fg[0];
    const fg1 = this._fg[1];
    const fg2 = this._fg[2];

    let phase = this._phase;
    let rng = this._rng >>> 0;
    let breathLp = this._breathLp;
    let breathHp = this._breathHp;
    let breathPrev = this._breathPrev;
    let dcPrevIn = this._dcPrevIn;
    let dcPrevOut = this._dcPrevOut;

    for (let n = 0; n < numFrames; n++) {
      // Deterministic xorshift32 white noise
      rng ^= rng << 13;
      rng ^= rng >>> 17;
      rng ^= rng << 5;
      rng = rng >>> 0;
      const white = rng / 0x80000000 - 1.0;

      // Soft band-limited breath turbulence (~450..3500 Hz)
      breathLp += 0.28 * (white - breathLp);
      breathHp = breathLp - breathPrev + 0.92 * breathHp;
      breathPrev = breathLp;

      // Smooth nonlinear glottal/reed pulse (asymmetric harmonic spectrum, alias-free)
      phase += dPhase;
      if (phase > 2.0 * Math.PI) phase -= 2.0 * Math.PI;
      const s1 = Math.sin(phase);
      const s2 = Math.sin(2.0 * phase + 0.45);
      const reed = Math.tanh(glottalDrive * (s1 + 0.35 * s2));

      const exc = reed * voicedAmp * 0.11 + breathHp * breathAmp * 0.16;

      // Parallel 3-formant bank
      const x0 = fc0 * fx[0] - fs0 * fy[0];
      const y0 = fs0 * fx[0] + fc0 * fy[0] + exc * fg0;
      fx[0] = x0;
      fy[0] = y0;

      const x1 = fc1 * fx[1] - fs1 * fy[1];
      const y1 = fs1 * fx[1] + fc1 * fy[1] + exc * fg1;
      fx[1] = x1;
      fy[1] = y1;

      const x2 = fc2 * fx[2] - fs2 * fy[2];
      const y2 = fs2 * fx[2] + fc2 * fy[2] + exc * fg2;
      fx[2] = x2;
      fy[2] = y2;

      const raw = x0 + x1 + x2 + reed * gr * 0.14;
      const hp = raw - dcPrevIn + 0.997 * dcPrevOut;
      dcPrevIn = raw;
      dcPrevOut = hp;

      outL[n] = ceil * Math.tanh(hp * panL * invCeil);
      outR[n] = ceil * Math.tanh(hp * panR * invCeil);
    }

    // Denormal flush
    for (let k = 0; k < 3; k++) {
      if (Math.abs(fx[k]) < 1e-18) fx[k] = 0;
      if (Math.abs(fy[k]) < 1e-18) fy[k] = 0;
    }

    this._phase = phase;
    this._rng = rng;
    this._breathLp = breathLp;
    this._breathHp = breathHp;
    this._breathPrev = breathPrev;
    this._dcPrevIn = dcPrevIn;
    this._dcPrevOut = dcPrevOut;
  }
}

/**
 * High-level helper combining `VocalTractAnatomy` and `VocalTractDSP`
 * (ready for offline rendering or AudioWorklet port forwarding).
 */
export class VocalTractController {
  /**
   * @param {{ sampleRate?: number }} [opts]
   */
  constructor(opts = {}) {
    this.anatomy = new VocalTractAnatomy();
    this.dsp = new VocalTractDSP(opts.sampleRate || 48000);
  }

  buildFromTopology(topo) {
    this.dsp.reset();
    return this.anatomy.buildFromTopology(topo);
  }

  /**
   * Update anatomy from a snapshot frame and push control signals to the DSP.
   * @param {Float32Array | Float64Array} pos
   * @param {Uint16Array | null} piece
   * @param {number} dt
   * @param {{ discontinuity?: boolean, wobbleMod?: number, pan?: number }} [opts]
   */
  updateFrame(pos, piece, dt, opts = {}) {
    const m = this.anatomy.measureFrame(pos, piece, dt, Boolean(opts.discontinuity));
    this.dsp.setControl({
      squeakLevel: m.squeakLevel,
      gruntLevel: m.gruntLevel,
      gaspLevel: m.gaspLevel,
      neckAreaRatio: m.neckAreaRatio,
      wobbleMod: opts.wobbleMod ?? 0,
      pan: opts.pan ?? 0,
    });
    return m;
  }
}

/**
 * Main-thread AudioWorklet wrapper for Boop's Physical Vocal Tract (C6).
 * Uses a relative module URL so static sub-path hosting (including web preview) works.
 */
export class VocalTractSynth {
  /**
   * @param {{ sampleRate?: number, workletUrl?: string }} [opts]
   */
  constructor(opts = {}) {
    this.sampleRate = opts.sampleRate || 48000;
    this.workletUrl = opts.workletUrl || new URL("./vocal_tract_worklet.js", import.meta.url).href;
    /** @type {BaseAudioContext | null} */
    this.ctx = null;
    /** @type {AudioWorkletNode | null} */
    this.node = null;
    /** @type {GainNode | null} */
    this.output = null;
    this.workletLoaded = false;
    this.gain = 0.68;
  }

  /**
   * @param {BaseAudioContext} audioCtx
   * @param {string} [workletUrl]
   */
  async init(audioCtx, workletUrl = this.workletUrl) {
    this.ctx = audioCtx;
    this.sampleRate = audioCtx.sampleRate || this.sampleRate;
    this.output = audioCtx.createGain();
    this.output.gain.value = 1.0;

    if (!audioCtx.audioWorklet || typeof AudioWorkletNode === "undefined") {
      this.workletLoaded = false;
      return false;
    }

    await audioCtx.audioWorklet.addModule(workletUrl);
    this.node = new AudioWorkletNode(audioCtx, "boop-vocal-tract", {
      numberOfInputs: 0,
      numberOfOutputs: 1,
      outputChannelCount: [2],
    });
    this.node.connect(this.output);
    this.workletLoaded = true;
    this.node.port.postMessage({ type: "set_gain", value: this.gain });
    return true;
  }

  /** @param {{ squeakLevel?: number, gruntLevel?: number, gaspLevel?: number, neckAreaRatio?: number, wobbleMod?: number, pan?: number }} ctrl */
  setControl(ctrl) {
    if (!this.node) return false;
    this.node.port.postMessage({
      type: "control",
      squeakLevel: ctrl.squeakLevel ?? 0,
      gruntLevel: ctrl.gruntLevel ?? 0,
      gaspLevel: ctrl.gaspLevel ?? 0,
      neckAreaRatio: ctrl.neckAreaRatio ?? 1.0,
      wobbleMod: ctrl.wobbleMod ?? 0,
      pan: ctrl.pan ?? 0,
    });
    return true;
  }

  /** @param {number} value */
  setGain(value) {
    this.gain = clamp(finiteOr(value, 0.68), 0, 2);
    this.node?.port.postMessage({ type: "set_gain", value: this.gain });
  }

  reset() {
    this.node?.port.postMessage({ type: "reset" });
  }

  /** @param {AudioNode} dest */
  connect(dest) {
    if (this.output && dest) this.output.connect(dest);
  }

  disconnect() {
    try {
      this.output?.disconnect();
    } catch {
      // ignore
    }
  }
}
