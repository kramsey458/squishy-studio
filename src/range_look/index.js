/**
 * The Range's look: the one entry of the modules in this folder.
 *
 * client/src/range_view.js makes one ``RangeLook`` and tells it five things: the Range shows or
 * hides (``setOn``), a stage's rig is built (``setLevel``), a barrier broke (``debris``), a frame
 * passes (``update``). client/src/scene.js draws through ``render`` while the Range shows. The
 * look changes no physics, no camera motion and no control: it draws what the view already knows.
 *
 * The page's address: ``?look=off`` keeps the old look (for a comparison), ``?look=low``,
 * ``?look=medium`` or ``?look=high`` picks a quality level.
 *
 * A page that draws on the CPU (a software renderer, no graphics driver) gets the level "soft"
 * (quality.js): 60 % of the pixels' side, no shadow map, no multisampling, no ground cover, the far
 * plates from pictures. Measured on the lab's CPU renderer (12 cores) at 1280x720 with no frame
 * limit: see docs/worklog/look.md, "A CPU renderer". The levels of Settings are too slow there
 * (Low: the server closes the connection). On a computer with fewer than 8 cores the old look
 * stays. ``?look=soft`` turns the level on anywhere, ``?look=off`` gives the old look.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { BoopShade, LookBoop } from "./boop.js";
import { LookFar } from "./far.js";
import { LookFx } from "./fx.js";
import { LookFlight } from "./flight.js";
import { HurtLook } from "./hurt.js";
import { LookPieces } from "./pieces.js";
import { LookLighting } from "./lighting.js";
import { dressMarks } from "./marks.js";
import { LOOK_U } from "./materials.js";
import { lookOfLevel, stageLook } from "./palette.js";
import { LookPost } from "./post.js";
import { LEVELS, LookQuality, askedLevel, softCapable, softRenderer } from "./quality.js";
import { mountLookSetting } from "./settings.js";
import { LookRigs, setRigEnv } from "./rigs.js";
import { LookSky } from "./sky.js";
import { LookWorld } from "./world.js";

const MEASURE_AFTER = 24; // frames of Medium before the start's measure
const MEASURE_FRAMES = 4; // frames in the measure

/** The look for ``view``, or null when the page's address or a CPU renderer with few cores turns it off. */
export function createRangeLook(view) {
  const asked = askedLevel();
  if (asked === "off") return null;
  try {
    if (!asked && softRenderer(view.studio.renderer.getContext()) && !softCapable()) {
      if (typeof window !== "undefined") window.__squishyLookOff = "cpu renderer, few cores";
      return null;
    }
    return new RangeLook(view);
  } catch (err) {
    console.warn("range look: off after an error", err);
    return null;
  }
}

export class RangeLook {
  /** @param {import("../range_view.js").RangeView} view */
  constructor(view) {
    this.view = view;
    const studio = view.studio;
    this.studio = studio;
    this.floorY = studio.roomMin[1];
    this.on = false;
    this.look = null;
    this.time = 0;
    this.lighting = new LookLighting(studio);
    this.sky = new LookSky();
    this.world = new LookWorld(this.floorY, studio.roomMin[0], studio.renderer);
    this.far = new LookFar(this.floorY, studio.renderer);
    this.fx = new LookFx();
    this.post = new LookPost(studio.renderer);
    this.boop = new LookBoop(studio);
    this.shade = new BoopShade();
    // The old backdrop and the old Range lights go out of the scene (the view still moves them)
    for (const o of [view.ground, view.lane, view.far, view.hemi, view.sun, view.sun?.target, ...(view.mids || []), ...(view.clouds || [])]) {
      if (o) view.group.remove(o);
    }
    view.group.add(this.sky.mesh, this.world.group, this.far.group, this.fx.group, this.shade.mesh);
    this.rigs = new LookRigs(view);
    this.hurt = new HurtLook(this);
    this.pieces = new LookPieces(this.rigs);
    this.flight = new LookFlight(this);
    dressMarks(view);
    this.closeCam = null;
    this.cpu = softRenderer(studio.renderer.getContext());
    this.quality = new LookQuality((name, lv) => this._applyQuality(name, lv), undefined, undefined, this.cpu);
    this._warm = 0;
    mountLookSetting(this.quality);
    this._render = (renderer, scene, camera) => this.render(scene, camera);
    if (typeof window !== "undefined") {
      // For the checks and the pictures (no control of the game)
      window.__squishyLook = {
        stats: () => this.stats(),
        setQuality: (name) => this.quality.set(String(name)),
        choose: (choice) => this.quality.choose(String(choice)),
        get quality() {
          return this.stats().quality;
        },
        closeup: (on, at = null) => this.setCloseup(Boolean(on), at),
        // The look of an injury with no hard launch (the pictures of a hurt Boop at rest): the look only, the sim does not change
        injure: (part = 1, kind = "ko", how = "crush") => this.hurt._gave(Number(part), String(kind), 1.2, String(how)),
        part: (name, on) => this._part(String(name), Boolean(on)),
        levels: Object.keys(LEVELS),
        debug: () => this, // the look itself, for a check that must read the scene
      };
    }
  }

  _applyQuality(name, lv) {
    this.level = lv;
    this.lighting.sun.castShadow = lv.shadow > 0;
    if (lv.shadow > 0) this.lighting.setShadowSize(lv.shadow);
    this.world.setDetail(lv.grass, lv.density, lv.tree);
    this.far.setDetail(lv.paint, lv.bake, lv.bakePx);
    const ratio = this.studio.renderer.getPixelRatio();
    this.post.configure({ scale: Math.min(1, lv.maxRatio / Math.max(1, ratio)) * (lv.scale || 1), samples: lv.samples, bloom: lv.bloom });
    this.post.setGrain(lv.grain);
    this.hurt?.warm();
    this.flight?.warm();
    if (this.on) this.pieces?.warm(this.view.group);
  }

  /** For the cost measure by part (no control of the game): show or hide one part of the look. */
  _part(name, on) {
    if (name === "shadow") {
      this.lighting.sun.castShadow = on && this.level.shadow > 0;
      return true;
    }
    if (name === "post") {
      // The frame with no grade pass: straight to the screen (a measure only, the picture is wrong)
      this.studio.renderHook = on ? this._render : null;
      return true;
    }
    const parts = { sky: this.sky.mesh, far: this.far.group, clouds: this.far.clouds, world: this.world.group, grass: this.world.grass, flats: this.world.flats.mesh, rig: this.view.rigGroup, boop: this.studio.softGroup || null };
    if (!parts[name]) return false;
    parts[name].visible = on;
    return true;
  }

  /** The Range shows or hides: the look's light, world and grade come and go with it. */
  setOn(on) {
    if (on === this.on) return;
    this.on = on;
    const st = this.studio;
    this.lighting.setOn(on);
    if (on) {
      this._roomWas = st.roomGroup ? st.roomGroup.visible : true;
      if (st.roomGroup) st.roomGroup.visible = false;
      st.renderHook = this._render;
      if (!this.look) this._setStage(stageLook(0));
      this.hurt.warm();
      this.flight.warm();
      this.pieces.warm(this.view.group);
    } else {
      if (st.roomGroup) st.roomGroup.visible = this._roomWas !== false;
      if (st.renderHook === this._render) st.renderHook = null;
      this.fx.clear();
      if (this._replay?.on) this.replay(false);
      this.hurt.clear();
      this.setCloseup(false);
    }
    this.boop.setEnv(this.lighting.envTexture);
    this.boop.setOn(on);
  }

  /** The painted world, the light and the grade of ``look`` (palette.js: a stage's or a long course's). */
  _setStage(look) {
    if (look === this.look) return;
    this.look = look;
    LOOK_U.uLookWrap.value = 0.3;
    this.lighting.setStage(look);
    setRigEnv(this.lighting.envTexture);
    this.sky.setStage(look, this.lighting.dir);
    this.world.setStage(look);
    this.far.setStage(look);
    this.post.setStage(look);
    this.fx.setStage(look);
    this.boop.setStage(look);
    this.boop.setEnv(this.lighting.envTexture);
  }

  /** The view built the rig of ``level`` (range_view.js setLevel). */
  setLevel(level) {
    const view = this.view;
    this._setStage(lookOfLevel(level));
    this.rigs.setFloor(view.rigY);
    this.rigs.dressLevel(level);
    this.flight.setLevel(level);
    // The landmark stands behind the rig's far end, or where a long course puts it
    let end = view.rigX + 10;
    for (const pc of level?.pieces || []) end = Math.max(end, view.rigX + Number(pc.pos?.[0] || 0));
    const lmAt = this.look.kit.landmarkAt;
    this.world.setLandmarkAt(lmAt != null ? view.rigX + lmAt : end + 9);
    this.fx.clear();
    this.hurt.clear();
    this.hurt.warm();
    this.flight.warm();
    if (this.on) this.pieces.warm(this.view.group);
  }

  /** A RANGE event from the server (range_mode.js hands each one on): the injury reads it. */
  event(ev) {
    if (this.on) this.hurt.event(ev);
  }

  /** The view set the rig up for the next launch (range_view.js resetRun): Boop is whole again. */
  resetRun() {
    this.hurt.clear();
  }

  /** The run ended (range_mode.js, when it keeps the replay's clip). */
  runEnd() {
    this.hurt.runEnd();
  }

  /**
   * A replay of the run's last seconds starts or stops (range_mode.js startReplay, stopReplay).
   * ``durationS``: the clip's length in the run's own time.
   */
  replay(on, durationS = 0) {
    this._replay = { on: Boolean(on), dur: Math.max(0.05, Number(durationS) || 0), t: 0, k: this._replay?.k || 0, last: performance.now() };
    const band = typeof document !== "undefined" ? document.querySelector(".rg-strip")?.getBoundingClientRect().bottom || 0 : 0;
    this._replay.top = band / Math.max(1, window.innerHeight || 1);
    this.hurt.replay(Boolean(on), durationS);
    if (typeof document !== "undefined") document.body.classList.toggle("rg-replay", Boolean(on));
  }

  /** A real piece of a broken barrier (range_slabs.js syncSlabs): the look dresses it one time. */
  slab(entry, s) {
    if (this.on) this.pieces.dressSlab(entry, s);
  }

  /** The mark of a near miss on the barrier ``it`` (range_slabs.js syncDamage). */
  crack(group, it, share, hitT, side) {
    if (this.on) this.pieces.dressCrack(group, it, share, hitT, side);
  }

  /** The view threw the debris of the barrier ``it`` into ``slots`` (range_view.js _spawnDebris). */
  debris(it, slots, n, vel) {
    const com = this.view?._com;
    if (com && Number.isFinite(Number(com[0])) && Number.isFinite(Number(com[1]))) {
      LOOK_U.uLookBoop.value.set(Number(com[0]), Number(com[1]), Number(com[2]) || 0);
    }
    this.rigs.dressDebris(it, slots, n);
    const g = it.group;
    this.fx.breakAt(it.mat, g.position.x, g.position.y, it.len, g.rotation.z, vel, this.view.rigY);
  }

  /** Each frame while the Range shows (range_view.js update). */
  update(dt, com, pos = null, detachedLimbs = null, comBody = null) {
    if (!this.on) return;
    const d = Math.min(0.1, Math.max(0, Number(dt) || 0));
    this.time += d;
    LOOK_U.uLookTime.value = this.time;
    const f = this.view.frame;
    const D = (0.5 * f.h) / Math.tan((0.5 * f.fov * Math.PI) / 180);
    const cy = this.studio.camera.position.y;
    if (com) LOOK_U.uLookBoop.value.set(com[0], com[1], com[2] || 0);
    this.world.update(f.cx, f.w, f.h, D);
    this.far.update(f.cx, cy, f.w, f.h, D, this.post.rt ? this.post.rt.width : 1920);
    // The shadows cover the lane in view, the shoulder behind it and what stands over the view
    this.lighting.fit(f.cx - 0.5 * f.w - 3, f.cx + 0.5 * f.w + 1, this.floorY - 0.4, Math.max(this.floorY + 4, cy + 0.5 * f.h + 1.5));
    this.rigs.sync();
    this.flight.update();
    this.pieces.stepWarm(f.cx, this.floorY);
    const rp = this._replay;
    if (rp && (rp.on || rp.k > 0)) {
      // The frame comes in 0.25 s and goes in 0.2 s of real time. The line follows the clip's time
      const now = performance.now();
      const real = Math.min(0.1, (now - rp.last) / 1000);
      rp.last = now;
      rp.k = rp.on ? Math.min(1, rp.k + real / 0.25) : Math.max(0, rp.k - real / 0.2);
      if (rp.on) rp.t += d;
      this.post.replay(rp.k * rp.k * (3 - 2 * rp.k), rp.t / rp.dur, rp.top);
    }
    this.fx.update(d);
    this.boop.update();
    // The soft shade under Boop, on what is under him
    const drawn = com ? this._drawnCentre(com) : null;
    this._boopAt = drawn;
    this.shade.update(drawn ? drawn[0] : NaN, drawn ? drawn[2] : NaN, this.rigs.tops, this.view.rigY);
    // The Far Field: ``pos`` is in the solver's frame, and ``comBody`` is his centre in that frame
    // (the view puts the marks' group at the frame's origin). A move of the origin is no motion
    const cb = comBody || com;
    const off = com && cb ? com[0] - cb[0] + 7919 * (com[1] - cb[1]) : 0;
    if (off !== this._frameOff) {
      this._frameOff = off;
      this.hurt._com = null;
    }
    this.hurt.update(d, pos, cb, detachedLimbs);
    if (this.closeCam && com) {
      const c = this.closeCam;
      c.aspect = this.studio.camera.aspect;
      // Boop as drawn (in the launcher the view draws him in its seat, away from his body's own place)
      const at = this.closeAt || this._drawnCentre(com);
      c.position.set(at[0] - 0.2, at[1] + 0.1, 2.5);
      c.lookAt(at[0], at[1], 0);
      c.updateProjectionMatrix();
      c.updateMatrixWorld();
    }
  }

  /**
   * The middle of Boop's body parts as the view draws them, or ``com``: [x, y, his lowest point].
   */
  _drawnCentre(com) {
    const c = this.view._centW;
    const n = this.view.parts?.surf?.length ? 7 : 0;
    let x = 0;
    let y = 0;
    let k = 0;
    let lo = Infinity;
    for (let i = 0; i < n; i++) {
      if (!Number.isFinite(c[3 * i]) || (c[3 * i] === 0 && c[3 * i + 1] === 0)) continue;
      x += c[3 * i];
      y += c[3 * i + 1];
      lo = Math.min(lo, c[3 * i + 1]);
      k += 1;
    }
    // A part's centre is about 0.07 m over its lowest skin
    return k ? [x / k, y / k, lo - 0.07] : [com[0], com[1], com[1] - 0.2];
  }

  /** Draw the frame through the grade (scene.js render calls this while the Range shows). */
  render(scene, camera) {
    const cam = this.closeCam || camera;
    this.world.flats.prepare(); // the trees' sheet, when it waits for its paint
    if (this.quality.wantsMeasure) {
      // Auto: after some frames of Medium (the shaders are built), take the true cost of a frame
      this._warm += 1;
      if (this._warm >= MEASURE_AFTER) {
        this._warm = 0;
        this.quality.measured(this._measure(scene, cam));
      }
    } else this._warm = 0;
    this.quality.tick(performance.now());
    this.post.render(scene, cam);
    // The Boop cam's window goes over the picture (client/src/boop_cam.js)
    if (this.afterPost) this.afterPost(this.post);
  }

  /**
   * The cost of one frame at the level of now (ms): some frames drawn one after the other, and a
   * read of one pixel that waits until the GPU has ended them (no wait for the screen in it).
   */
  _measure(scene, cam) {
    const gl = this.studio.renderer.getContext();
    const px = new Uint8Array(4);
    try {
      this.post.render(scene, cam);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
      const t0 = performance.now();
      for (let k = 0; k < MEASURE_FRAMES; k++) this.post.render(scene, cam);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
      return (performance.now() - t0) / MEASURE_FRAMES;
    } catch {
      return 0;
    }
  }

  /**
   * A second camera close to Boop, for a picture of his material (the page's camera stays as it
   * is). With ``at`` ([x, y]) it looks at that place, for a picture of a thing that left him.
   */
  setCloseup(on, at = null) {
    this.closeAt = on && Array.isArray(at) ? [Number(at[0]) || 0, Number(at[1]) || 0] : null;
    if (!on) {
      this.closeCam = null;
      return;
    }
    this.closeCam = new THREE.PerspectiveCamera(22, this.studio.camera.aspect, 0.2, 400);
  }

  stats() {
    const r = this.studio.renderer;
    return {
      on: this.on,
      hurt: this.hurt.stats(),
      flight: this.flight.stats(),
      quality: this.quality.name,
      fixed: this.quality.fixed,
      steps: this.quality.steps,
      choice: this.quality.choice,
      cpu: this.cpu,
      startMs: this.quality.startMs,
      stage: this.look?.key || null,
      lights: this.lighting.activeLights(),
      lightNames: this.lighting.activeLightNames(),
      shadow: this.lighting.sun.castShadow ? this.lighting.sun.shadow.mapSize.x : 0,
      grass: this.world.grassCount,
      flats: this.world.flats.count || 0,
      farBakes: this.far.bakes,
      calls: this.post.calls || 0,
      triangles: this.post.triangles || 0,
      target: this.post.rt ? [this.post.rt.width, this.post.rt.height, this.post.samples] : null,
      pixelRatio: r.getPixelRatio(),
      boop: this.boop.family,
      thin: this.boop.baked || null,
      // For the squint check of a picture: where Boop and each goal's board are (world x, y)
      boopAt: this._boopAt ? this._boopAt.slice(0, 2) : null,
      goals: (this.rigs.goals || []).map((g) => ({ x: g.disc.position.x, y: g.disc.position.y, done: g.done })),
      shade: this.shade.mesh.visible ? { y: this.shade.mesh.position.y, a: this.shade.mesh.material.opacity } : null,
    };
  }
}
