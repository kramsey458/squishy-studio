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
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LookBoop } from "./boop.js";
import { LookFar } from "./far.js";
import { LookFx } from "./fx.js";
import { LookLighting } from "./lighting.js";
import { LOOK_U } from "./materials.js";
import { stageIndexOf, stageLook } from "./palette.js";
import { LookPost } from "./post.js";
import { LEVELS, LookQuality, askedLevel, softRenderer } from "./quality.js";
import { LookRigs, setRigEnv } from "./rigs.js";
import { LookSky } from "./sky.js";
import { LookWorld } from "./world.js";

/** The look for ``view``, or null when the page's address turns it off. */
export function createRangeLook(view) {
  if (askedLevel() === "off") return null;
  try {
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
    this.far = new LookFar(this.floorY);
    this.fx = new LookFx();
    this.post = new LookPost(studio.renderer);
    this.boop = new LookBoop(studio);
    // The old backdrop and the old Range lights go out of the scene (the view still moves them)
    for (const o of [view.ground, view.lane, view.far, view.hemi, view.sun, view.sun?.target, ...(view.mids || []), ...(view.clouds || [])]) {
      if (o) view.group.remove(o);
    }
    view.group.add(this.sky.mesh, this.world.group, this.far.group, this.fx.group);
    this.rigs = new LookRigs(view);
    this.closeCam = null;
    this.soft = softRenderer(studio.renderer.getContext());
    this.quality = new LookQuality((name, lv) => this._applyQuality(name, lv), askedLevel(), this.soft ? "low" : "medium");
    this._render = (renderer, scene, camera) => this.render(scene, camera);
    if (typeof window !== "undefined") {
      // For the checks and the pictures (no control of the game)
      window.__squishyLook = {
        stats: () => this.stats(),
        setQuality: (name) => this.quality.set(String(name)),
        get quality() {
          return this.stats().quality;
        },
        closeup: (on) => this.setCloseup(Boolean(on)),
        levels: Object.keys(LEVELS),
      };
    }
  }

  _applyQuality(name, lv) {
    this.level = lv;
    this.lighting.setShadowSize(lv.shadow);
    this.world.setDetail(lv.grass, lv.density, lv.tree);
    this.far.setDetail(lv.paint);
    const ratio = this.studio.renderer.getPixelRatio();
    this.post.configure({ scale: Math.min(1, lv.maxRatio / Math.max(1, ratio)), samples: lv.samples, bloom: lv.bloom });
    this.post.setGrain(lv.grain);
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
      if (!this.look) this._setStage(0);
    } else {
      if (st.roomGroup) st.roomGroup.visible = this._roomWas !== false;
      if (st.renderHook === this._render) st.renderHook = null;
      this.fx.clear();
      this.setCloseup(false);
    }
    this.boop.setEnv(this.lighting.envTexture);
    this.boop.setOn(on);
  }

  _setStage(index) {
    const look = stageLook(index);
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
    this._setStage(stageIndexOf(level?.key));
    this.rigs.setFloor(view.rigY);
    this.rigs.dressLevel(level);
    // The landmark stands behind the rig's far end
    let end = view.rigX + 10;
    for (const pc of level?.pieces || []) end = Math.max(end, view.rigX + Number(pc.pos?.[0] || 0));
    this.world.setLandmarkAt(end + 9);
    this.fx.clear();
  }

  /** The view threw the debris of the barrier ``it`` into ``slots`` (range_view.js _spawnDebris). */
  debris(it, slots, n, vel) {
    this.rigs.dressDebris(it, slots, n);
    const g = it.group;
    this.fx.breakAt(it.mat, g.position.x, g.position.y, it.len, g.rotation.z, vel, this.view.rigY);
  }

  /** Each frame while the Range shows (range_view.js update). */
  update(dt, com) {
    if (!this.on) return;
    const d = Math.min(0.1, Math.max(0, Number(dt) || 0));
    this.time += d;
    LOOK_U.uLookTime.value = this.time;
    const f = this.view.frame;
    const D = (0.5 * f.h) / Math.tan((0.5 * f.fov * Math.PI) / 180);
    const cy = this.studio.camera.position.y;
    if (com) LOOK_U.uLookBoop.value.set(com[0], com[1], com[2] || 0);
    this.world.update(f.cx, f.w, f.h, D);
    this.far.update(f.cx, cy, f.w, f.h, D);
    // The shadows cover the lane in view, the shoulder behind it and what stands over the view
    this.lighting.fit(f.cx - 0.5 * f.w - 3, f.cx + 0.5 * f.w + 1, this.floorY - 0.4, Math.max(this.floorY + 4, cy + 0.5 * f.h + 1.5));
    this.rigs.sync();
    this.fx.update(d);
    this.boop.update();
    if (this.closeCam && com) {
      const c = this.closeCam;
      c.aspect = this.studio.camera.aspect;
      // Boop as drawn (in the launcher the view draws him in its seat, away from his body's own place)
      const at = this._drawnCentre(com);
      c.position.set(at[0] - 0.2, at[1] + 0.1, 2.5);
      c.lookAt(at[0], at[1], 0);
      c.updateProjectionMatrix();
      c.updateMatrixWorld();
    }
  }

  /** The middle of Boop's body parts as the view draws them, or ``com``. */
  _drawnCentre(com) {
    const c = this.view._centW;
    const n = this.view.parts?.surf?.length ? 7 : 0;
    let x = 0;
    let y = 0;
    let k = 0;
    for (let i = 0; i < n; i++) {
      if (!Number.isFinite(c[3 * i]) || (c[3 * i] === 0 && c[3 * i + 1] === 0)) continue;
      x += c[3 * i];
      y += c[3 * i + 1];
      k += 1;
    }
    return k ? [x / k, y / k] : [com[0], com[1]];
  }

  /** Draw the frame through the grade (scene.js render calls this while the Range shows). */
  render(scene, camera) {
    this.quality.tick(performance.now());
    this.post.render(scene, this.closeCam || camera);
  }

  /** A second camera close to Boop, for a picture of his material (the page's camera stays as it is). */
  setCloseup(on) {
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
      quality: this.quality.name,
      fixed: this.quality.fixed,
      steps: this.quality.steps,
      soft: this.soft,
      stage: this.look?.key || null,
      lights: this.lighting.activeLights(),
      lightNames: this.lighting.activeLightNames(),
      shadow: this.lighting.sun.shadow.mapSize.x,
      grass: this.world.grassCount,
      flats: this.world.flats.count || 0,
      calls: this.post.calls || 0,
      triangles: this.post.triangles || 0,
      target: this.post.rt ? [this.post.rt.width, this.post.rt.height, this.post.samples] : null,
      pixelRatio: r.getPixelRatio(),
      boop: this.boop.family,
      thin: this.boop.baked || null,
    };
  }
}
