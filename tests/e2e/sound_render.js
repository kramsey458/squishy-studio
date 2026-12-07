/**
 * Offline render of one recorded play session through the real client sound code.
 *
 * The page loads a session that `tests/e2e/sound_sessions.py` recorded from the
 * stand-in physics, builds the client's AudioManager on an OfflineAudioContext
 * (the same `attachContext()` that a user gesture calls in the live game), and
 * feeds it frame by frame, in the order of `client/src/main.js`: the events of
 * each snapshot (`handleEvent`, Boop's mind, the vocal anatomy), then the
 * per-frame updates (`updateBodies`, `updateContinuousContact`, the vocal tract).
 * `OfflineAudioContext.suspend()` stops the render at each 60 Hz tick, so the
 * sound code sees the same `currentTime` as in the live game.
 *
 * `window.renderSession({ session, solo })` returns the stereo mix (Float32,
 * base64) and a log: every one-shot sound that started, by layer, every voice
 * interval, and the AudioManager status. With `solo`, every other layer goes to
 * a muted bus, so a layer can be heard and measured on its own with the same
 * rate limits and voice stealing as in the full mix.
 */

import { AudioManager, bytesToBase64 } from "../../client/src/audio.js";
import { createDefaultSensesSettings, resolveEffectiveSenses } from "../../client/src/feel_logic.js";
import { BoopMind } from "../../client/src/mind.js";
import { EVENT_TYPE } from "../../client/src/protocol.js";
import { VocalTractAnatomy } from "../../client/src/vocal_tract.js";

const SAMPLE_RATE = 48000;
const TAIL_SEC = 0.6;
const BTN_ACT = 1;

/** One-shot SoundSynth methods and the layer each one belongs to. */
const ONE_SHOT_LAYERS = {
  _playImpact: "impact",
  _playPropImpact: "prop_impact",
  _playTear: "tear",
  _playSliver: "sliver",
  _playStateChirp: "state",
  _playToolCue: "tool",
  _playHeal: "arp",
  _playUnlock: "arp",
  playRewardTick: "reward",
  _playRollback: "rollback",
  _playPropPop: "prop_pop",
  playMindCue: "mind",
};

export const LAYERS = [
  ...new Set(Object.values(ONE_SHOT_LAYERS)),
  "stretch",
  "whoosh",
  "modal_strike",
  "modal_contact",
  "vocal",
];

async function fetchJson(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`fetch ${url}: ${r.status}`);
  return r.json();
}

async function fetchF32(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`fetch ${url}: ${r.status}`);
  return new Float32Array(await r.arrayBuffer());
}

function waitFor(pred, ms, what) {
  const t0 = performance.now();
  return new Promise((resolve, reject) => {
    const tick = () => {
      if (pred()) return resolve(true);
      if (performance.now() - t0 > ms) return reject(new Error(`timeout waiting for ${what}`));
      setTimeout(tick, 20);
    };
    tick();
  });
}

function topoArrays(t) {
  return {
    tri: Uint32Array.from(t.tri),
    restPos: Float32Array.from(t.restPos),
    part: Uint8Array.from(t.part),
    piece: Uint16Array.from(t.piece),
    triMaterial: Uint8Array.from(t.triMaterial),
    body: Uint8Array.from(t.body),
    nTris: t.nTris,
    nVerts: t.nVerts,
    bodyId: 0,
  };
}

/** SoundSynth buses that one-shot sounds connect to. */
const BUS_KEYS = ["mixBus", "contactBus", "stretchBus", "airBus", "rewardBus", "extraBus"];

/** Send an AudioNode that feeds the mix bus to a muted bus instead. */
function reroute(node, mute) {
  if (!node) return;
  try {
    node.disconnect();
  } catch {
    // not connected
  }
  node.connect(mute);
}

/**
 * Render one session.
 * @param {{ session: string, base?: string, solo?: string | null, opts?: any }} args
 */
async function renderSession(args) {
  const base = args.base || "../../out/sound/sessions/";
  const solo = args.solo || null;
  const doc = await fetchJson(`${base}${args.session}.json`);
  const posAll = await fetchF32(`${base}${args.session}.pos.f32`);
  const frames = doc.frames;
  const tick = doc.tickSec;
  const durationSec = doc.durationSec + TAIL_SEC;

  // Saved settings of an earlier render must not leak into this one
  try {
    localStorage.clear();
  } catch {
    // no storage
  }
  // Senses as main.js resolves them at start-up (defaults, nothing saved)
  const senses = resolveEffectiveSenses(createDefaultSensesSettings());

  const am = new AudioManager({});
  await waitFor(() => am.modalSynth.ready, 8000, "modal modes");
  am.setModalEnabled(senses.modalAudio);
  am.setVocalEnabled(senses.vocalTract);
  am.setMindAudioEnabled(senses.mind);
  if (args.opts && typeof args.opts.extraSounds === "boolean" && typeof am.setExtraSounds === "function") {
    am.setExtraSounds(args.opts.extraSounds);
  }

  const ctx = new OfflineAudioContext(2, Math.ceil(SAMPLE_RATE * durationSec), SAMPLE_RATE);
  await am.attachContext(ctx);
  am.unlocked = true;
  const synth = am.synth;
  if (doc.room) am.setRoomBounds(doc.room.min, doc.room.max);

  // ---- logging and solo routing -------------------------------------------
  const mute = ctx.createGain();
  mute.gain.value = 0;
  mute.connect(ctx.destination);
  const starts = [];
  const voices = [];
  const modalStrikes = [];

  for (const [method, layer] of Object.entries(ONE_SHOT_LAYERS)) {
    if (typeof synth[method] !== "function") continue;
    const orig = synth[method].bind(synth);
    synth[method] = (...a) => {
      const t = ctx.currentTime;
      let ok;
      if (solo && solo !== layer) {
        // Old graph: one mixBus. New graph: one bus for each family.
        const saved = BUS_KEYS.filter((k) => synth[k]).map((k) => [k, synth[k]]);
        for (const [k] of saved) synth[k] = mute;
        try {
          ok = orig(...a);
        } finally {
          for (const [k, v] of saved) synth[k] = v;
        }
      } else {
        ok = orig(...a);
      }
      if (ok) starts.push({ layer, t: Number(t.toFixed(5)) });
      return ok;
    };
  }
  const origReg = synth._registerVoice.bind(synth);
  let maxActiveVoices = 0;
  synth._registerVoice = (startTime, dur, prio, stopFn) => {
    voices.push([Number(startTime.toFixed(5)), Number((startTime + dur).toFixed(5)), prio]);
    const r = origReg(startTime, dur, prio, stopFn);
    // After pruning and stealing: the voices that sound at this start
    maxActiveVoices = Math.max(maxActiveVoices, synth.activeVoices.length);
    return r;
  };
  const origStrike = am.modalSynth.strike.bind(am.modalSynth);
  am.modalSynth.strike = (p) => {
    modalStrikes.push({ t: Number(ctx.currentTime.toFixed(5)), impulse: p.impulse, speed: p.speed });
    if (solo === "modal_contact") return true;
    return origStrike(p);
  };
  if (solo === "modal_strike") am.setModalOptions({ continuousContact: false });

  if (solo) {
    // Continuous voices: old graph (noiseGain/toneGain, gain) or new graph (out)
    const sn = synth._stretchNodes;
    if (solo !== "stretch" && sn) {
      if (sn.out) reroute(sn.out, mute);
      else {
        reroute(sn.noiseGain, mute);
        reroute(sn.toneGain, mute);
      }
    }
    const wn = synth._whooshNodes;
    if (solo !== "whoosh" && wn) reroute(wn.out || wn.gain, mute);
    if (solo !== "modal_strike" && solo !== "modal_contact") reroute(am.modalSynth.output, mute);
    if (solo !== "vocal") reroute(am.vocalSynth.output, mute);
  }

  // ---- the frame loop (main.js order) ---------------------------------------
  const mind = new BoopMind();
  const anatomy = new VocalTractAnatomy();
  const topoByFrame = new Map(doc.topologies.map((t) => [t.frame, t]));
  let piece = null;
  let posOff = 0;
  const posOffsets = frames.map((f) => {
    const o = posOff;
    posOff += f.nVerts * 3;
    return o;
  });
  const comVel = new Float32Array(3);
  const prevCom = new Float32Array(3);
  let hasCom = false;
  let derivedSpeed = 0;
  let prevCursor = null;
  let mindCues = 0;

  function applyTopology(t) {
    const ta = topoArrays(t);
    piece = ta.piece;
    if (ta.nVerts === 1528) am.setSurfaceTriangles(ta.tri, ta.nTris);
    if (senses.vocalTract) anatomy.buildFromTopology(ta);
  }
  if (topoByFrame.has(0)) applyTopology(topoByFrame.get(0));

  function processFrame(i) {
    const f = frames[i];
    if (topoByFrame.has(f.f)) applyTopology(topoByFrame.get(f.f));
    const pos = posAll.subarray(posOffsets[i], posOffsets[i] + f.nVerts * 3);

    // Client-derived centre-of-mass velocity (scene.js: smoothed, teleport-clamped)
    let cx = 0, cy = 0, cz = 0;
    const n = f.nVerts;
    for (let k = 0; k < n; k++) {
      cx += pos[k * 3];
      cy += pos[k * 3 + 1];
      cz += pos[k * 3 + 2];
    }
    cx /= n; cy /= n; cz /= n;
    if (!hasCom || f.discontinuity) {
      comVel.fill(0);
      derivedSpeed = 0;
      hasCom = true;
    } else {
      const vx = (cx - prevCom[0]) / tick;
      const vy = (cy - prevCom[1]) / tick;
      const vz = (cz - prevCom[2]) / tick;
      if (Math.hypot(vx, vy, vz) < 22.0) {
        const a = 1.0 - Math.exp(-tick / 0.032);
        comVel[0] += (vx - comVel[0]) * a;
        comVel[1] += (vy - comVel[1]) * a;
        comVel[2] += (vz - comVel[2]) * a;
      }
      derivedSpeed = Math.hypot(comVel[0], comVel[1], comVel[2]);
    }
    prevCom[0] = cx; prevCom[1] = cy; prevCom[2] = cz;

    // 1. Snapshot events (state.onEvent)
    for (const e of f.events) {
      const ev = {
        type: e[0], body: e[1], a: e[2], b: e[3],
        pos: [e[4], e[5], e[6]], vec: [e[7], e[8], e[9]],
        magnitude: e[10], param: e[11],
      };
      am.handleEvent(ev, { timeSec: f.t, pos, nVerts: f.nVerts, comVel });
      if (ev.type === EVENT_TYPE.IMPACT && senses.vocalTract && anatomy.ready) anatomy.onImpact(ev);
      if (senses.mind) {
        const cues = [];
        mind.handleEvent(ev, { activeTool: f.tool }, cues);
        for (const c of cues) if (am.playMindVoice(c)) mindCues++;
      }
    }
    // The page plays the one contact sound of a snapshot in a microtask after its event
    // loop. Here the render resumes in this callback, so play it now (same time).
    if (typeof am.flushContacts === "function") am.flushContacts();

    // 2. Animation frame
    const body = f.bodies[0] || null;
    if (senses.mind) {
      const head = f.anchors.length >= 3 ? [f.anchors[0], f.anchors[1], f.anchors[2]] : null;
      const cur = f.cursor;
      const cv = prevCursor
        ? [(cur[0] - prevCursor[0]) / tick, (cur[1] - prevCursor[1]) / tick, 0]
        : [0, 0, 0];
      prevCursor = cur;
      const acting = (f.buttons & BTN_ACT) !== 0;
      let gentlePet = false;
      if (head && f.tool === 0 && !acting) {
        const dh = Math.hypot(cur[0] - head[0], cur[1] - head[1], cur[2] - head[2]);
        const cs = Math.hypot(cv[0], cv[1], cv[2]);
        gentlePet = dh < 0.24 && cs > 0.04 && cs < 1.8;
      }
      const out = mind.step({
        dt: tick,
        body,
        headPos: head,
        headForward: null,
        props: f.props,
        activeTool: f.tool,
        cursorWorldPos: cur,
        cursorVel: cv,
        cursorActing: acting,
        gentlePet,
        discontinuity: f.discontinuity,
      });
      for (const c of out.voiceTriggers) if (am.playMindVoice(c)) mindCues++;
    }
    am.updateBodies(f.bodies, tick, derivedSpeed);
    if (senses.modalAudio) {
      const g = f.gravity;
      am.updateContinuousContact({
        timeSec: f.t,
        dtSec: tick,
        pos,
        nVerts: f.nVerts,
        body,
        comVel,
        gravityMag: g ? Math.hypot(g[0], g[1], g[2]) : 9.81,
      });
    }
    if (senses.vocalTract && anatomy.ready && piece) {
      const m = anatomy.measureFrame(pos, piece, tick, f.discontinuity);
      const pan = f.anchors.length >= 1 ? f.anchors[0] / 1.2 : 0;
      am.updateVocalTract(m, pan, 0);
    }
  }

  // Stop the render at each tick and feed that tick
  const t0 = 0.02;
  for (let i = 0; i < frames.length; i++) {
    const ts = t0 + i * tick;
    ctx.suspend(ts).then(() => {
      try {
        processFrame(i);
      } finally {
        ctx.resume();
      }
    });
  }
  const wall0 = performance.now();
  const rendered = await ctx.startRendering();
  const wallMs = performance.now() - wall0;

  const ch0 = rendered.getChannelData(0);
  const ch1 = rendered.getChannelData(1);
  const inter = new Float32Array(ch0.length * 2);
  for (let k = 0; k < ch0.length; k++) {
    inter[2 * k] = ch0[k];
    inter[2 * k + 1] = ch1[k];
  }
  return {
    session: args.session,
    solo,
    sampleRate: SAMPLE_RATE,
    frames: ch0.length,
    renderWallMs: Math.round(wallMs),
    pcmBase64: bytesToBase64(new Uint8Array(inter.buffer)),
    starts,
    voices,
    modalStrikes,
    maxActiveVoices,
    mindCues,
    status: am.getStatus(),
  };
}

window.renderSession = renderSession;
window.SOUND_LAYERS = LAYERS;
window.soundRenderReady = true;
