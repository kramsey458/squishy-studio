// "The room follows the screen": a check of the BUILT web preview on a helper computer (scripts/mac_job.py).
//
//   node tests/tools_mac/jobs/room_follows_screen.cjs --dir dist/preview --out out [--only 390x844]
//
// The page picks the room once, from the free space of the screen, before the in-browser server starts
// (client/src/camera_fit.js pickRoom). So each of the six sizes gets its own page load. For each size:
//   - the room that the page picked (window.__squishyPreview.room) and the room of HELLO (the same),
//     the safe area that the pick measured before HELLO against the live one after HELLO,
//   - gate A2: the 8 corners of that room with the live camera, inside the live safe area by 8 px or more,
//   - gate D2: Boop's standing height on screen at rest,
//   - gates B2 and C2: hard throws at the left wall, the right wall, the back wall and the ceiling. Every
//     animation frame: Boop's screen box against the safe area, Boop's world box, and the camera matrices,
//   - gate G2: screenshots at rest and in the middle of a hard throw.
// At 390x844 also gate F2: 20 hard throws to the side walls; Boop must touch a side wall in 15 or more, and
// no frame may show a part of Boop outside the safe area. Then a rotation to 844x390 and back: the room stays,
// the camera refits, the corners stay inside.
// Console errors are counted for each page.
"use strict";

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const F = require("./boop_framing.cjs");

const { sleep, round } = F;
const OUT = F.OUT;
const onlyArg = process.argv.indexOf("--only");
const ONLY = onlyArg >= 0 ? process.argv[onlyArg + 1] : null;

const SIZES = [
  { label: "desktop", w: 1280, h: 720, mobile: false },
  { label: "desktop_fullhd", w: 1920, h: 1080, mobile: false },
  { label: "ultrawide", w: 2560, h: 1080, mobile: false },
  { label: "phone_portrait", w: 390, h: 844, mobile: true },
  { label: "phone_landscape", w: 844, h: 390, mobile: true },
  { label: "tablet_portrait", w: 768, h: 1024, mobile: true },
];
const SIDE_WALL_EPS = 0.02; // m: Boop's world box this near a side wall counts as a hit
const F2_THROWS = 20;

// Every animation frame: Boop's screen box against the fitted safe area, Boop's world box, the camera.
async function startFrameProbe(page) {
  await page.evaluate(() => {
    const v = window.__squishyView;
    const st = v.getState();
    const safe = st.safe;
    const m0 = v.getCameraMatrices();
    const p = { running: true, frames: 0, outside: 0, minMargin: Infinity, worst: null, maxWorld: 0, maxProj: 0,
      wmin: [Infinity, Infinity, Infinity], wmax: [-Infinity, -Infinity, -Infinity], safe };
    const tick = () => {
      if (!p.running) return;
      const b = window.__squishy.getBodyScreenBounds(0);
      if (b) {
        const m = Math.min(b.minX - safe.left, safe.right - b.maxX, b.minY - safe.top, safe.bottom - b.maxY);
        if (m < p.minMargin) { p.minMargin = m; p.worst = [b.minX, b.minY, b.maxX, b.maxY]; }
        if (m < 0) p.outside++;
      }
      const wb = v.getBodyWorldBox(0);
      if (wb) for (let k = 0; k < 3; k++) { p.wmin[k] = Math.min(p.wmin[k], wb.min[k]); p.wmax[k] = Math.max(p.wmax[k], wb.max[k]); }
      const mm = v.getCameraMatrices();
      for (let i = 0; i < 16; i++) {
        p.maxWorld = Math.max(p.maxWorld, Math.abs(mm.world[i] - m0.world[i]));
        p.maxProj = Math.max(p.maxProj, Math.abs(mm.projection[i] - m0.projection[i]));
      }
      p.frames++;
      requestAnimationFrame(tick);
    };
    window.__roomProbe = p;
    requestAnimationFrame(tick);
  });
}

async function stopFrameProbe(page) {
  return page.evaluate(() => {
    const p = window.__roomProbe;
    p.running = false;
    return { frames: p.frames, outside: p.outside, min_margin_px: p.minMargin, worst: p.worst,
      max_world_change: p.maxWorld, max_projection_change: p.maxProj, world_min: p.wmin, world_max: p.wmax };
  });
}

function sideWallHit(probe, room) {
  return probe.world_min[0] <= room.min[0] + SIDE_WALL_EPS || probe.world_max[0] >= room.max[0] - SIDE_WALL_EPS;
}

// One throw with the per-frame probe; a screenshot 400 ms after the release (the middle of the throw).
async function probedThrow(page, kind, w, h, room, shot) {
  await F.settleBoop(page);
  await startFrameProbe(page);
  const thrown = await F.hardThrow(page, kind, w, h);
  await sleep(400);
  if (shot) await page.screenshot({ path: path.join(OUT, shot) });
  await sleep(3200);
  const p = await stopFrameProbe(page);
  return {
    kind, thrown, frames: p.frames, outside_frames: p.outside, min_margin_px: round(p.min_margin_px),
    worst_box: p.worst ? p.worst.map((x) => round(x)) : null, camera_max_world_change: p.max_world_change,
    camera_max_projection_change: p.max_projection_change, side_wall_hit: sideWallHit(p, room),
    world_min: p.world_min.map((x) => round(x, 3)), world_max: p.world_max.map((x) => round(x, 3)),
  };
}

async function roomInfo(page) {
  return page.evaluate(() => {
    const pick = window.__squishyPreview ? window.__squishyPreview.room : null;
    const st = window.__squishyView.getState();
    const live = window.__squishyView.measureSafeArea();
    return { pick, room: st.room, live_safe: live, fit_safe: st.safe, mode: st.mode };
  });
}

async function checkSize(browser, url, size) {
  const rep = { console_errors: [] };
  const opts = size.mobile
    ? { viewport: { width: size.w, height: size.h }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 }
    : { viewport: { width: size.w, height: size.h } };
  const { ctx, page } = await F.openPage(browser, url, opts, rep);
  const out = { label: size.label, width: size.w, height: size.h };
  try {
    const info = await roomInfo(page);
    const room = info.room;
    out.pick = info.pick ? { width: info.pick.width, height: info.pick.height, rule: info.pick.rule,
      model_boop_frac: round(info.pick.boopFrac, 4),
      safe_before_hello: { top: round(info.pick.safe.top), bottom: round(info.pick.safe.bottom),
        left: round(info.pick.safe.left), right: round(info.pick.safe.right) } } : null;
    out.hello_room = room;
    out.room_matches_pick = Boolean(info.pick) &&
      JSON.stringify(room) === JSON.stringify({ min: info.pick.min, max: info.pick.max });
    out.safe_after_hello = { top: round(info.live_safe.top), bottom: round(info.live_safe.bottom),
      left: round(info.live_safe.left), right: round(info.live_safe.right) };
    out.reserve_error_px = info.pick ? {
      top: round(info.live_safe.top - info.pick.safe.top), bottom: round(info.live_safe.bottom - info.pick.safe.bottom),
    } : null;

    // Gates A2 and D2 at rest, screenshot (G2).
    out.layout = await F.layout(page, size.label, size.w, size.h);
    await page.screenshot({ path: path.join(OUT, `rest_${size.w}x${size.h}.png`) });

    // Gates B2 and C2: four hard throws, per-frame probe; one screenshot in the middle of each throw (G2).
    out.throws = [];
    for (const kind of ["left", "right", "back", "ceiling"]) {
      out.throws.push(await probedThrow(page, kind, size.w, size.h, room, `throw_${size.w}x${size.h}_${kind}.png`));
    }
    out.gate_b2 = out.throws.every((t) => t.thrown && t.outside_frames === 0 && t.frames > 0);
    out.gate_c2 = out.throws.every((t) => t.camera_max_world_change === 0 && t.camera_max_projection_change === 0);

    if (size.w === 390 && size.h === 844) {
      // Gate F2: 20 hard throws to the side walls.
      const f2 = [];
      for (let i = 0; i < F2_THROWS; i++) {
        f2.push(await probedThrow(page, i % 2 ? "right" : "left", size.w, size.h, room, null));
      }
      out.f2 = {
        throws: f2.length,
        side_wall_hits: f2.filter((t) => t.side_wall_hit).length,
        outside_frames: f2.reduce((a, t) => a + t.outside_frames, 0),
        frames: f2.reduce((a, t) => a + t.frames, 0),
        min_margin_px: Math.min(...f2.map((t) => t.min_margin_px)),
        camera_max_world_change: Math.max(...f2.map((t) => t.camera_max_world_change)),
        per_throw: f2.map((t) => ({ kind: t.kind, hit: t.side_wall_hit, out: t.outside_frames, m: t.min_margin_px,
          x: [t.world_min[0], t.world_max[0]] })),
      };
      out.gate_f2 = out.f2.side_wall_hits >= 15 && out.f2.outside_frames === 0;

      // Rotation: the room stays, the camera refits to the same room.
      await F.settleBoop(page);
      await F.setSize(page, 844, 390);
      const rot = await page.evaluate(() => {
        const v = window.__squishyView;
        const st = v.getState();
        const safe = v.measureSafeArea();
        let m = Infinity;
        for (const c of v.projectRoomCorners()) m = Math.min(m, c.x - safe.left, safe.right - c.x, c.y - safe.top, safe.bottom - c.y);
        return { room: st.room, mode: st.mode, corner_min_margin_px: m };
      });
      await page.screenshot({ path: path.join(OUT, "rotated_390x844_to_844x390.png") });
      await F.setSize(page, 390, 844);
      const back = await page.evaluate(() => window.__squishyView.getState().room);
      out.rotation = { ...rot, corner_min_margin_px: round(rot.corner_min_margin_px),
        room_unchanged: JSON.stringify(rot.room) === JSON.stringify(room) && JSON.stringify(back) === JSON.stringify(room) };
    }
    out.app_errors = await page.evaluate(() => window.__squishy.consoleErrors || []);
  } catch (e) {
    out.error = String(e && e.stack ? e.stack : e).slice(0, 2000);
  }
  out.console_errors = rep.console_errors;
  await ctx.close();
  return out;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const { server, url } = await F.serve(F.DIST_DIR);
  const metal = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"];
  const browser = await chromium.launch({ headless: true, channel: "chromium", args: metal });
  const rep = { url, sizes: [] };
  for (const size of SIZES) {
    if (ONLY && ONLY !== `${size.w}x${size.h}`) continue;
    rep.sizes.push(await checkSize(browser, url, size));
    fs.writeFileSync(path.join(OUT, "room_follows_screen.json"), JSON.stringify(rep, null, 2));
  }
  await browser.close();
  server.close();
  rep.summary = rep.sizes.map((s) => ({
    size: `${s.width}x${s.height}`,
    room: s.pick ? `${s.pick.width} x ${s.pick.height} (${s.pick.rule})` : null,
    room_matches_hello: s.room_matches_pick,
    boop_pct: s.layout ? round(s.layout.boop_stand_frac * 100, 1) : null,
    a2_corner_margin_px: s.layout ? s.layout.corner_min_margin_px : null,
    b2: s.gate_b2, c2: s.gate_c2,
    b2_min_margin_px: s.throws ? Math.min(...s.throws.map((t) => t.min_margin_px)) : null,
    walls: s.throws ? s.throws.map((t) => `${t.kind}:${t.side_wall_hit ? "side" : "-"}`).join(" ") : null,
    f2: s.f2 ? `${s.f2.side_wall_hits}/${s.f2.throws} side-wall hits, ${s.f2.outside_frames} frames outside of ${s.f2.frames}` : undefined,
    rotation: s.rotation ? `room unchanged ${s.rotation.room_unchanged}, corners ${s.rotation.corner_min_margin_px} px` : undefined,
    reserve_error_px: s.reserve_error_px,
    console_errors: s.console_errors.length,
    error: s.error ? s.error.slice(0, 200) : undefined,
  }));
  fs.writeFileSync(path.join(OUT, "room_follows_screen.json"), JSON.stringify(rep, null, 2));
  console.log(JSON.stringify(rep.summary, null, 2));
  if (rep.sizes.some((s) => s.error)) process.exit(1);
})().catch((e) => { console.error(e); process.exit(1); });
