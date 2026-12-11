/**
 * The room builder of the play room (docs/PROTOCOL.md section 11): the Build
 * tool, its tray, the mouse and keys in build mode, the save, and the side
 * scroll of the view over a larger room.
 *
 * Desktop first (mouse and keyboard). In build mode:
 *
 * - drag on empty space: draw a plank or a spike board (from the press point)
 * - click on empty space: put a peg or a short piece
 * - TOYS: a fan, a bounce pad, a mattress or a spring from the toy box, on the floor where you
 *   click (no count in the room); the balloons and the rocket go on Boop
 * - drag a piece: move it (it moves in the world while you drag: push Boop with it)
 * - drag a round handle: change the length and the angle
 * - drag the square at a piece's top corner: make it bigger or smaller ([ and ] too)
 * - drag the arrow tip of a fan or a pad: longer is stronger (a fan's arrow also aims it)
 * - right-click a piece, or Delete: remove it. "Clear all" asks one time more.
 * - 1 to 3: choose a piece. Shift while drawing: angles in steps of 15 degrees.
 * - Escape: drop the selection, then leave build mode
 *
 * The view in a larger room: it follows Boop with a calm dead zone, with a
 * speed and an acceleration limit (client/src/side_scroll_logic.js). The
 * mouse wheel and the arrow keys move it along the hall (Ctrl + wheel zooms).
 * No shake, no roll, no jump (docs/FEEL.md, the owner's rule).
 *
 * The room pays nothing: no money, no rank and no goal here (docs/GAME.md).
 */
import { computeCameraFit } from "./camera_fit.js";
import { BTN, EVENT_TYPE } from "./protocol.js";
import { flightPieces } from "./controls_logic.js";
import { RoomPieces, pieceIdOfParty } from "./room_pieces.js";
import {
  CLICK_DRAG_M,
  EDIT_HINT,
  FALLBACK_KINDS,
  HANDLE,
  PIECE_UI,
  POWER_HINT,
  SAVE_KEY,
  SEGMENT_KINDS,
  SIZE_HINT,
  buildSaveFromScene,
  clampToRoom,
  dragHandle,
  handleAt,
  handlePoints,
  isEmptySave,
  nearestStep,
  parseSave,
  pieceAt,
  pieceFromDrag,
  pieceSize,
  sizeSteps,
  tuneLimits,
} from "./room_build_logic.js";
import { SideScroll } from "./side_scroll_logic.js";
import { createIconSvg } from "./tool_icons.js";
import { TOY_ICONS } from "./toybox.js";
import { ROOM_FAN_TILT, TOY_FALLBACK, roomScale, roomToyAt, roomToyGrow, roomToyHalf, roomToyLeft, roomToySpec } from "./toybox_logic.js";
import { ToyboxView } from "./toybox_view.js";
import { BodyToysView } from "./body_toys_view.js";
import { RangeSound } from "./range_sound.js";

/** Pixels of pointer slack when the player picks a piece or a handle. */
const PICK_PX = 9;
const HANDLE_PX = 13;
/** A move drag sends the new place to the server at most this often (ms). */
const MOVE_SEND_MS = 66;
/** Edge auto-scroll while dragging: the band (px) and the speed (view widths per second). */
const EDGE_PX = 48;
const EDGE_VIEWS_PER_S = 0.8;
/** One wheel notch (100 px of delta) moves the view by this share of the view width. */
const WHEEL_VIEWS_PER_100PX = 0.22;
/** The view follows Boop again when he moves faster than this (m/s) after a manual scroll. */
const FOLLOW_AGAIN_MPS = 1.6;
const CLEAR_ARM_MS = 3000;

const CSS = `
.tool-bar .build-group { background: rgba(255, 247, 237, 0.85); border-color: rgba(234, 88, 12, 0.22); }
.tool-bar .build-group .tier-tag { color: #c2410c; }
.tool-bar .tool-btn.build-open { border-color: rgba(234, 88, 12, 0.45); }
.tool-bar .tool-btn.build-done { background: #1d4ed8; border-color: #1d4ed8; color: #fff; }
.tool-bar .tool-btn.size-btn { min-width: 30px; justify-content: center; padding: 4px 6px; }
.tool-bar .tool-btn.clear-armed { background: #dc2626; border-color: #b91c1c; color: #fff; }
.tool-bar .hall-map { position: relative; width: 128px; height: 22px; flex-shrink: 0; border-radius: 6px;
  background: #e2e8f0; border: 1px solid rgba(24, 34, 52, 0.18); cursor: pointer; overflow: hidden; }
.tool-bar .hall-map .hm-view { position: absolute; top: 1px; bottom: 1px; border-radius: 4px;
  background: rgba(37, 99, 235, 0.18); border: 1.5px solid #2563eb; box-sizing: border-box; pointer-events: none; }
.tool-bar .hall-map .hm-piece { position: absolute; width: 2px; background: #92400e; pointer-events: none; }
.tool-bar .toy-btn .toy-icon { display: inline-flex; width: 30px; height: 22px; }
.tool-bar .toy-btn .toy-icon svg { width: 30px; height: 22px; }
.tool-bar .toy-btn.toy-empty { opacity: 0.55; }
.tool-bar .hall-map .hm-boop { position: absolute; width: 6px; height: 6px; margin: -3px 0 0 -3px; border-radius: 50%;
  background: #f97316; pointer-events: none; }
`;

function safeStorage() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/**
 * @param {{connection:any, state:any, scene:any, hud:any, input:any, audio?:any}} deps
 */
const BODY_TOY_SCALE = 0.8;

export function mountRoomBuild({ connection, state, scene, hud, input, audio }) {
  const canvas = scene.canvas;
  const pieces3d = new RoomPieces(scene.scene);
  // The toys of the toy box (server/toybox.py): the Range toys' bodies at the room's scale
  let toyBox = null; // HELLO.range.toybox
  const toyView = new ToyboxView({ group: pieces3d.group, look: null });
  pieces3d.toyKit = {
    view: toyView,
    scale: roomScale(null),
    half: (toy, size) => roomToyHalf(toyBox, toy, size),
    grow: (toy, size) => roomToyGrow(toyBox, toy, size),
  };
  // The balloons and the rocket on Boop in the room (the Range draws its own: client/src/range_mode.js).
  // A bit smaller than on the Range: the start room is 1.5 m high.
  const bodyToys = new BodyToysView(scene.scene, BODY_TOY_SCALE);
  const partSum = new Float64Array(7 * 3);
  const partN = new Int32Array(7);
  const toySound = new RangeSound(audio); // the same pop and blast as on the Range
  const scroll = new SideScroll();
  const storage = safeStorage();
  const mySeqs = new Set();

  const st = {
    room: null,
    pieces: [],
    kinds: FALLBACK_KINDS,
    startW: 2.4,
    startH: 1.5,
    building: false,
    kind: "plank",
    selected: -1,
    /** A placed piece to select when the SCENE with it comes (the reply comes first). */
    selectOnScene: -1,
    hover: -1,
    drag: null,
    restorePending: false,
    restoreChecked: false,
    lastSave: "",
    clearArmedUntil: 0,
    viewKey: "",
    viewW: 2.4,
    viewH: 1.5,
    pointer: null,
    lastFrameMs: 0,
    trayKey: "",
    wheelScrolls: false,
    hallMap: null,
    notice: "",
    hoverHandle: -1,
    rangeOn: false,
  };

  // The aim line of a thrown prop flies past the room's pieces and through its fans' air.
  if (input) {
    input.flightPiecesFn = () => flightPieces(st.pieces, st.kinds, st.room?.tune?.fan || null);
  }

  if (typeof document !== "undefined") {
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  // ---- Commands ------------------------------------------------------------

  /** Send a command of this module. Its failed reply does not show the general error toast. */
  function send(payload) {
    const before = connection.seq;
    let p;
    try {
      p = connection.sendCommand(payload);
    } catch (err) {
      return Promise.reject(err);
    }
    if (connection.seq !== before) mySeqs.add(connection.seq >>> 0);
    return p;
  }

  function showHint(text, ms = 2600) {
    hud.showToolHintText?.(text, ms);
  }

  function place(spec) {
    const cmd = { cmd: "place_piece", kind: spec.kind, pos: spec.pos, angle: spec.angle, length: spec.length };
    if (Number.isFinite(spec.size)) cmd.size = spec.size;
    if (Number.isFinite(spec.power)) cmd.power = spec.power;
    send(cmd)
      .then((rep) => {
        if (rep?.ok && typeof rep.result?.id === "number") {
          // The server sends the reply before the SCENE that holds the new piece
          if (pieceById(rep.result.id)) select(rep.result.id);
          else st.selectOnScene = rep.result.id;
        } else if (rep?.result?.reason === "max_pieces") {
          showHint(`The room holds ${st.room?.max_pieces ?? 120} pieces. Remove a piece first.`, 3400);
        }
      })
      .catch(() => {});
  }

  /** Put a toy of the toy box on the floor at x. */
  function placeToy(toy, x) {
    const floor = Number(st.room?.min?.[1]) || 0;
    send({ cmd: "place_piece", toy, pos: [x, floor] })
      .then((rep) => {
        if (rep?.ok && typeof rep.result?.id === "number") {
          if (pieceById(rep.result.id)) select(rep.result.id);
          else st.selectOnScene = rep.result.id;
        } else if (rep?.result?.reason === "no_toys") {
          const name = (toyBox?.toys?.[toy] || TOY_FALLBACK.toys[toy])?.name || "toy";
          showHint(`All your ${name.toLowerCase()}s are out. Right click one to take it back.`, 3400);
        }
      })
      .catch(() => {});
  }

  /** The toy key of a tray kind ("toy:fan"), or "". */
  /** Put a toy on Boop (the balloons, the rocket) or take it off: the Range's toy_pack, in the room. */
  function wearToy(toy, on) {
    send({ cmd: "toy_pack", toy, on }).catch(() => {});
  }

  /** The rocket on Boop burns while the F key is down (in the room, out of the build; server/toybox.py hold). */
  let burning = false;
  function burnToy(on) {
    if (on === burning) return;
    burning = on;
    send({ cmd: "range_burn", on }).catch(() => {});
  }

  /** The world centre of each surface part of Boop (body 0) from the drawn positions, or null. */
  function bodyCentres() {
    const pos = state.interpPos;
    const n = Math.min(state.nVerts || 0, state.part?.length || 0);
    if (!pos || n === 0) return null;
    partSum.fill(0);
    partN.fill(0);
    for (let i = 0; i < n; i++) {
      if (state.body?.[i] !== 0) continue;
      const p = state.part[i];
      if (p >= 7) continue;
      partSum[3 * p] += pos[3 * i];
      partSum[3 * p + 1] += pos[3 * i + 1];
      partSum[3 * p + 2] += pos[3 * i + 2];
      partN[p] += 1;
    }
    if (!partN[0] || !partN[1] || !partN[2] || !partN[4]) return null;
    return (i) => (partN[i] ? [partSum[3 * i] / partN[i], partSum[3 * i + 1] / partN[i], partSum[3 * i + 2] / partN[i]] : null);
  }

  function toyOfKind(kind) {
    return typeof kind === "string" && kind.startsWith("toy:") ? kind.slice(4) : "";
  }

  /** The toy under a room point, or null. */
  function toyAtQ(q) {
    return roomToyAt(toyBox, st.pieces, q, st.room);
  }

  function movePiece(id, fields) {
    send({ cmd: "move_piece", id, ...fields }).catch(() => {});
  }

  function removePiece(id) {
    if (id < 0) return;
    if (st.selected === id) select(-1);
    send({ cmd: "remove_piece", id }).catch(() => {});
  }

  function setRoomSize(width, height) {
    send({ cmd: "set_room", width, height }).catch(() => {});
  }

  // ---- Selection, hover, tray ---------------------------------------------

  function pieceById(id) {
    return st.pieces.find((p) => p.id === id) || null;
  }

  function select(id) {
    st.selectOnScene = -1;
    st.selected = pieceById(id) ? id : -1;
    pieces3d.setSelected(st.selected);
    hud._updateToolHint?.();
  }

  function setHover(id) {
    if (id === st.hover) return;
    st.hover = id;
    pieces3d.setHover(id);
    hud._updateToolHint?.();
  }

  function enterBuild() {
    if (st.building || !st.room) return;
    st.building = true;
    scroll.scrollTo(scroll.x, scroll.y); // hold the view where it is while the player builds
    hud._renderTools?.();
    hud._updateToolHint?.();
  }

  function exitBuild() {
    if (!st.building) return;
    st.building = false;
    st.drag = null;
    pieces3d.setGhost(null);
    select(-1);
    setHover(-1);
    if (canvas) canvas.style.cursor = "";
    scroll.follow();
    hud._renderTools?.();
    hud._updateToolHint?.();
  }

  function chooseKind(kind) {
    st.kind = kind;
    pieces3d.setGhost(null);
    select(-1);
    hud._renderTools?.();
    hud._updateToolHint?.();
  }

  function makeBtn(label, icon, title, onClick, extraClass = "") {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `tool-btn ${extraClass}`.trim();
    b.title = title;
    if (icon) b.appendChild(createIconSvg(icon, "tool-icon"));
    const t = document.createElement("span");
    t.className = "tool-lbl";
    t.textContent = label;
    b.appendChild(t);
    b.addEventListener("click", (ev) => {
      ev.preventDefault();
      onClick(b);
    });
    return b;
  }

  function group(tag, extraClass = "") {
    const g = document.createElement("div");
    g.className = `tier-group ${extraClass}`.trim();
    const t = document.createElement("span");
    t.className = "tier-tag";
    t.textContent = tag;
    g.appendChild(t);
    return g;
  }

  /** The tray: it takes the place of the tool bar in build mode. */
  function renderTray(bar) {
    st.trayKey = trayKey();
    if (!st.building) return false;
    bar.innerHTML = "";
    const g0 = group("BUILD", "build-group");
    g0.appendChild(
      makeBtn("Done", "done", "Leave build mode (Esc)", () => exitBuild(), "build-done")
    );
    bar.appendChild(g0);

    const g1 = group("PIECES", "build-group");
    PIECE_UI.forEach((ui, i) => {
      const b = makeBtn(ui.label, ui.icon, `${ui.label} (${i + 1}): ${ui.hint}`, () => chooseKind(ui.kind));
      b.dataset.kind = ui.kind;
      if (st.kind === ui.kind) b.classList.add("active");
      b.setAttribute("aria-pressed", st.kind === ui.kind ? "true" : "false");
      g1.appendChild(b);
    });
    bar.appendChild(g1);

    // The toy box: the same toys as on the Range (one inventory). A toy that the player owns has
    // no count in the room; the Range keeps the count on each stage.
    const gt = group("TOYS", "build-group toy-group");
    for (const key of toyBox?.order || TOY_FALLBACK.order) {
      const t = toyBox?.toys?.[key] || TOY_FALLBACK.toys[key];
      if (!t || t.where !== "course") continue;
      const kind = `toy:${key}`;
      const left = roomToyLeft(toyBox, st.room?.toys, key);
      const b = makeBtn(
        t.name,
        null,
        left > 0
          ? `${t.name}: ${t.does}. Click the floor to put it there. Right click it to take it back.`
          : `${t.name}: ${t.does}. Buy it in the Shop of the Range.`,
        () => chooseKind(kind),
        `toy-btn${left > 0 ? "" : " toy-empty"}`
      );
      const icon = document.createElement("span");
      icon.className = "toy-icon";
      icon.innerHTML = TOY_ICONS[key] || "";
      b.insertBefore(icon, b.firstChild);
      b.id = `btn-room-toy-${key}`;
      b.dataset.toy = key;
      if (st.kind === kind) b.classList.add("active");
      b.setAttribute("aria-pressed", st.kind === kind ? "true" : "false");
      gt.appendChild(b);
    }
    // The toys that Boop wears: a click puts one on him at once (the balloons lift him now, the
    // rocket waits for the F key), a second click takes it off
    const worn = st.room?.toys?.body || {};
    for (const key of toyBox?.order || TOY_FALLBACK.order) {
      const t = toyBox?.toys?.[key] || TOY_FALLBACK.toys[key];
      if (!t || t.where !== "body") continue;
      const owned = Number(st.room?.toys?.owned?.[key] ?? t.count ?? 0);
      const on = key === "balloons" ? worn.balloons === "lift" : worn.rocket === "ready" || worn.rocket === "burn";
      const tip =
        owned <= 0
          ? `${t.name}: ${t.does}. Buy it in the Shop of the Range.`
          : key === "rocket"
            ? "Rocket: click to strap it on his back. F: a short blast."
            : `${t.name}: ${t.does}. Click to tie them to his hand.`;
      const b = makeBtn(t.name, null, tip, () => wearToy(key, !on), `toy-btn${owned > 0 ? "" : " toy-empty"}`);
      const icon = document.createElement("span");
      icon.className = "toy-icon";
      icon.innerHTML = TOY_ICONS[key] || "";
      b.insertBefore(icon, b.firstChild);
      b.id = `btn-room-toy-${key}`;
      b.dataset.toy = key;
      if (on) b.classList.add("active");
      b.setAttribute("aria-pressed", on ? "true" : "false");
      gt.appendChild(b);
    }
    bar.appendChild(gt);

    const room = st.room;
    if (room) {
      const steps = sizeSteps(st.startW, st.startH, room.max_width, room.max_height);
      const w = room.max[0] - room.min[0];
      const h = room.max[1] - room.min[1];
      const g2 = group("ROOM", "build-group");
      if (steps.widths.length > 1) {
        g2.appendChild(createIconSvg("wide", "tool-icon"));
        const cur = nearestStep(steps.widths, w);
        for (const s of steps.widths) {
          const b = makeBtn(`${s.factor}×`, null, `Room width ${s.factor} times the start room`, () =>
            setRoomSize(s.value, h)
          , "size-btn");
          b.dataset.width = String(s.factor);
          if (cur === s) b.classList.add("active");
          g2.appendChild(b);
        }
      }
      if (steps.heights.length > 1) {
        g2.appendChild(createIconSvg("tall", "tool-icon"));
        const cur = nearestStep(steps.heights, h);
        for (const s of steps.heights) {
          const b = makeBtn(`${s.factor}×`, null, `Ceiling ${s.factor} times the start height`, () =>
            setRoomSize(w, s.value)
          , "size-btn");
          b.dataset.height = String(s.factor);
          if (cur === s) b.classList.add("active");
          g2.appendChild(b);
        }
      }
      if (scroll.active) g2.appendChild(renderHallMap());
      bar.appendChild(g2);
    }

    const g3 = group("", "build-group");
    g3.querySelector(".tier-tag").remove();
    const armed = performance.now() < st.clearArmedUntil;
    const clear = makeBtn(
      armed ? "Click again to clear" : "Clear all",
      "clear",
      "Remove all pieces (click two times)",
      () => {
        if (performance.now() < st.clearArmedUntil) {
          st.clearArmedUntil = 0;
          select(-1);
          send({ cmd: "clear_pieces" }).catch(() => {});
        } else {
          st.clearArmedUntil = performance.now() + CLEAR_ARM_MS;
          setTimeout(() => hud._renderTools?.(), CLEAR_ARM_MS + 30);
        }
        hud._renderTools?.();
      },
      armed ? "clear-armed" : ""
    );
    clear.disabled = st.pieces.length === 0;
    g3.appendChild(clear);
    bar.appendChild(g3);
    return true;
  }

  /** A small map of the hall in the tray: the view window, the pieces and Boop. Click it to go there. */
  function renderHallMap() {
    const map = document.createElement("div");
    map.className = "hall-map";
    map.title = "The hall: click to look there";
    const view = document.createElement("div");
    view.className = "hm-view";
    map.appendChild(view);
    const boop = document.createElement("div");
    boop.className = "hm-boop";
    map.appendChild(boop);
    map.addEventListener("pointerdown", (ev) => {
      ev.preventDefault();
      const r = map.getBoundingClientRect();
      const fx = (ev.clientX - r.left) / Math.max(1, r.width);
      const fy = 1 - (ev.clientY - r.top) / Math.max(1, r.height);
      const room = st.room;
      if (!room) return;
      const x = room.min[0] + fx * (room.max[0] - room.min[0]);
      const y = room.min[1] + fy * (room.max[1] - room.min[1]);
      scroll.scrollTo(x, y - st.viewH * 0.5);
    });
    st.hallMap = { map, view, boop, ticks: [] };
    updateHallMap();
    return map;
  }

  function updateHallMap() {
    const hm = st.hallMap;
    const room = st.room;
    if (!hm || !room || !hm.map.isConnected) return;
    const W = room.max[0] - room.min[0];
    const H = room.max[1] - room.min[1];
    const fx = (x) => ((x - room.min[0]) / W) * 100;
    const fy = (y) => ((y - room.min[1]) / H) * 100;
    hm.view.style.left = `${fx(scroll.x - st.viewW * 0.5).toFixed(2)}%`;
    hm.view.style.width = `${((st.viewW / W) * 100).toFixed(2)}%`;
    hm.view.style.top = `${(100 - fy(scroll.y + st.viewH)).toFixed(2)}%`;
    hm.view.style.bottom = `${fy(scroll.y).toFixed(2)}%`;
    if (scene._hasComPos) {
      hm.boop.style.left = `${fx(scene._comPos[0]).toFixed(2)}%`;
      hm.boop.style.top = `${(100 - fy(scene._comPos[1])).toFixed(2)}%`;
    }
    const ticks = hm.ticks;
    while (ticks.length < st.pieces.length) {
      const tick = document.createElement("div");
      tick.className = "hm-piece";
      hm.map.appendChild(tick);
      ticks.push(tick);
    }
    for (let i = 0; i < ticks.length; i++) {
      const p = st.pieces[i];
      const tick = ticks[i];
      if (!p || p.on === false) {
        tick.style.display = "none";
        continue;
      }
      tick.style.display = "";
      tick.style.left = `${fx(p.pos[0]).toFixed(2)}%`;
      tick.style.top = `${(100 - fy(p.pos[1]) - 12).toFixed(2)}%`;
      tick.style.height = "24%";
    }
  }

  /** The Build button at the start of the normal tool bar. */
  function addBuildButton(bar) {
    if (!st.room) return;
    const g = group("BUILD", "build-group");
    const b = makeBtn(
      "Build",
      "build",
      "Build: make the room bigger and put planks, pegs, spikes, pads and fans in it",
      () => enterBuild(),
      "build-open"
    );
    b.dataset.toolName = "build";
    g.appendChild(b);
    bar.insertBefore(g, bar.firstChild);
  }

  hud.toolBarOverride = (bar) => renderTray(bar);
  hud.onToolBarRendered = (bar) => addBuildButton(bar);
  hud.toolHintOverride = () => {
    if (st.notice) return st.notice;
    if (!st.building) return null;
    const sel = pieceById(st.selected);
    if (sel && st.hoverHandle === HANDLE.SIZE) return SIZE_HINT;
    if (sel && st.hoverHandle >= 0 && isPowerHandle(sel, st.hoverHandle)) return POWER_HINT;
    const selToy = sel?.params?.toy || pieceById(st.hover)?.params?.toy;
    if (selToy && (selToy === "fan" || selToy === "pad") && sel?.params?.toy) {
      return `Drag the toy along the floor. ${selToy === "fan" ? "The arrow: strength and aim." : "The arrow: strength."} The square: size.`;
    }
    if (selToy) return "Drag the toy along the floor. Right click it to take it back.";
    if (st.hover >= 0 || st.selected >= 0) return EDIT_HINT;
    const toy = toyOfKind(st.kind);
    if (toy) {
      const t = toyBox?.toys?.[toy] || TOY_FALLBACK.toys[toy];
      return `${t?.name || "Toy"}: ${t?.does || ""}. Click the floor to put it there.`;
    }
    const ui = PIECE_UI.find((u) => u.kind === st.kind);
    if (!ui) return null;
    return scroll.active ? `${ui.hint} Wheel: move along the room.` : ui.hint;
  };

  /** True for the strength tip of a fan (place 1) or a pad (place 3). */
  function isPowerHandle(p, h) {
    return (p.kind === "fan" && h === HANDLE.END1) || (p.kind === "pad" && h === HANDLE.POWER);
  }

  function handleUnder(sel, q, mpp) {
    // A toy: the fan and the pad have the size square and the strength arrow (handlePoints)
    return sel ? handleAt(sel, q, HANDLE_PX * mpp, st.kinds, st.room?.tune || null, st.room) : -1;
  }

  // ---- Pointer to the world -----------------------------------------------

  /** The point on the front plane of the pieces under a screen point. */
  function worldAt(cx, cy) {
    const ray = scene.getRayFromClientPoint(cx, cy);
    const z = pieces3d.frontZ;
    const dz = ray.dir[2];
    if (Math.abs(dz) < 1e-6) return null;
    const t = (z - ray.origin[2]) / dz;
    if (!(t > 0)) return null;
    return [ray.origin[0] + ray.dir[0] * t, ray.origin[1] + ray.dir[1] * t];
  }

  /** Metres per CSS pixel on the front plane near a screen point. */
  function metresPerPx(cx, cy) {
    const a = worldAt(cx, cy);
    const b = worldAt(cx + 10, cy);
    if (!a || !b) return 0.004;
    return Math.hypot(b[0] - a[0], b[1] - a[1]) / 10;
  }

  function onCanvas(ev) {
    return canvas && ev.target === canvas;
  }

  function stop(ev) {
    ev.stopPropagation();
    if (ev.cancelable) ev.preventDefault();
  }

  // ---- Build mode mouse ----------------------------------------------------

  window.addEventListener(
    "pointerdown",
    (ev) => {
      if (!st.building || !onCanvas(ev)) return;
      stop(ev);
      const q = worldAt(ev.clientX, ev.clientY);
      if (!q) return;
      const mpp = metresPerPx(ev.clientX, ev.clientY);
      st.pointer = [ev.clientX, ev.clientY];
      if (ev.button === 1) {
        st.drag = { mode: "pan", lastX: ev.clientX, lastY: ev.clientY, mpp };
        canvas.setPointerCapture?.(ev.pointerId);
        return;
      }
      if (ev.button === 2) {
        const hit = toyAtQ(q) || pieceAt(st.pieces, q, PICK_PX * mpp, st.kinds);
        if (hit) removePiece(hit.id);
        return;
      }
      if (ev.button !== 0) return;
      canvas.setPointerCapture?.(ev.pointerId);
      const sel = pieceById(st.selected);
      const h = handleUnder(sel, q, mpp);
      if (sel && h >= 0) {
        st.drag = { mode: "handle", pid: sel.id, handle: h, base: { ...sel }, spec: null, sentMs: 0 };
        return;
      }
      const hit = toyAtQ(q) || pieceAt(st.pieces, q, PICK_PX * mpp, st.kinds);
      if (hit) {
        select(hit.id);
        st.drag = {
          mode: "move",
          pid: hit.id,
          base: { ...hit },
          grab: [hit.pos[0] - q[0], hit.pos[1] - q[1]],
          start: q,
          moved: false,
          spec: null,
          sentMs: 0,
          lastSent: null,
        };
        return;
      }
      select(-1);
      const toy = toyOfKind(st.kind);
      if (toy) {
        // A toy: its ghost follows the pointer along the floor; the release puts it there
        st.drag = { mode: "toy", toy, spec: null };
        updateToy(q);
        return;
      }
      const start = clampToRoom(q, st.room);
      st.drag = { mode: "draw", start, end: start, spec: null };
      updateDraw(ev);
    },
    { capture: true }
  );

  /** The ghost of the toy that the pointer holds (red when none is left in the box). */
  function updateToy(q) {
    const d = st.drag;
    d.spec = roomToySpec(toyBox, d.toy, q[0], st.room);
    pieces3d.setGhost(d.spec, roomToyLeft(toyBox, st.room?.toys, d.toy) > 0);
  }

  /** The ghost of a toy in the hand (no button down): it shows where a click puts the toy. */
  function hoverToy(q) {
    const toy = toyOfKind(st.kind);
    if (!toy || st.hover >= 0) {
      if (!st.drag) pieces3d.setGhost(null);
      return;
    }
    pieces3d.setGhost(roomToySpec(toyBox, toy, q[0], st.room), roomToyLeft(toyBox, st.room?.toys, toy) > 0);
  }

  function updateDraw(ev) {
    const d = st.drag;
    const q = worldAt(ev.clientX, ev.clientY);
    if (!q) return;
    d.end = clampToRoom(q, st.room);
    d.spec = pieceFromDrag(st.kind, d.start, d.end, st.kinds, { shift: ev.shiftKey });
    pieces3d.setGhost(d.spec, true);
  }

  window.addEventListener(
    "pointermove",
    (ev) => {
      if (!st.building) return;
      if (!st.drag && !onCanvas(ev)) {
        setHover(-1);
        pieces3d.setGhost(null);
        return;
      }
      if (!onCanvas(ev) && !st.drag) return;
      stop(ev);
      st.pointer = [ev.clientX, ev.clientY, ev.shiftKey];
      const d = st.drag;
      const q = worldAt(ev.clientX, ev.clientY);
      if (!d) {
        if (!q) return;
        const mpp = metresPerPx(ev.clientX, ev.clientY);
        const sel = pieceById(st.selected);
        const h = handleUnder(sel, q, mpp);
        if (h !== st.hoverHandle) {
          st.hoverHandle = h;
          hud._updateToolHint?.();
        }
        const hit = toyAtQ(q) || pieceAt(st.pieces, q, PICK_PX * mpp, st.kinds);
        setHover(hit ? hit.id : -1);
        hoverToy(q);
        canvas.style.cursor = h === HANDLE.SIZE ? "nwse-resize" : h >= 0 ? "grab" : hit ? "move" : "crosshair";
        return;
      }
      if (d.mode === "pan") {
        const dx = (ev.clientX - d.lastX) * d.mpp;
        const dy = (ev.clientY - d.lastY) * d.mpp;
        d.lastX = ev.clientX;
        d.lastY = ev.clientY;
        scroll.dragBy(-dx, dy);
        return;
      }
      if (!q) return;
      if (d.mode === "draw") {
        updateDraw(ev);
      } else if (d.mode === "toy") {
        updateToy(q);
      } else if (d.mode === "move") {
        const p = clampToRoom([q[0] + d.grab[0], q[1] + d.grab[1]], st.room);
        if (!d.moved && Math.hypot(q[0] - d.start[0], q[1] - d.start[1]) < CLICK_DRAG_M * 0.5) return;
        d.moved = true;
        const toy = d.base.params?.toy;
        if (toy) {
          // A toy slides along the floor (a pad turns to face the room)
          d.spec = roomToySpec(toyBox, toy, p[0], st.room);
          if (!d.spec) return;
          pieces3d.setGhost(d.spec, true);
          sendMoveSoon(d, { pos: d.spec.pos });
          return;
        }
        d.spec = { ...d.base, pos: p };
        pieces3d.setGhost(d.spec, true);
        sendMoveSoon(d, { pos: p });
      } else if (d.mode === "handle") {
        const qq = d.handle === HANDLE.SIZE || isPowerHandle(d.base, d.handle) ? q : clampToRoom(q, st.room);
        const f = dragHandle(d.base, d.handle, qq, st.kinds, { shift: ev.shiftKey, tune: st.room?.tune || null });
        const toy = d.base.params?.toy;
        if (toy) {
          // A toy keeps its place on the floor: the square sizes the whole toy, the arrow sets its
          // strength (a fan: and its aim, up to ROOM_FAN_TILT from straight up)
          const tune = { size: f.size ?? d.base.size, power: f.power ?? d.base.power, angle: f.angle ?? d.base.angle };
          if (toy === "fan") tune.angle = Math.max(-ROOM_FAN_TILT, Math.min(ROOM_FAN_TILT, Number(tune.angle) || 0));
          else delete tune.angle;
          d.spec = roomToySpec(toyBox, toy, d.base.pos[0], st.room, tune);
          if (!d.spec) return;
          pieces3d.setGhost(d.spec, true);
          sendMoveSoon(d, tune);
          return;
        }
        d.spec = { ...d.base, ...f };
        pieces3d.setGhost(d.spec, true);
        sendMoveSoon(d, f);
      }
    },
    { capture: true }
  );

  /** While a piece is dragged, the server moves it too (a few times a second): Boop feels it. */
  function sendMoveSoon(d, fields) {
    const now = performance.now();
    if (now - d.sentMs < MOVE_SEND_MS) {
      d.pendingFields = fields;
      return;
    }
    d.sentMs = now;
    d.pendingFields = null;
    d.lastSent = fields;
    movePiece(d.pid, fields);
  }

  function endDrag(ev, cancel = false) {
    const d = st.drag;
    if (!d) return;
    st.drag = null;
    pieces3d.setGhost(null);
    try {
      canvas.releasePointerCapture?.(ev.pointerId);
    } catch {
      // not captured
    }
    if (cancel) {
      if ((d.mode === "move" || d.mode === "handle") && d.lastSent) {
        movePiece(d.pid, {
          pos: d.base.pos,
          angle: d.base.angle,
          length: d.base.length,
          size: pieceSize(d.base),
          ...(Number.isFinite(d.base.power) ? { power: d.base.power } : {}),
        });
      }
      return;
    }
    if (d.mode === "toy") {
      if (ev) {
        const q = worldAt(ev.clientX, ev.clientY);
        if (q) d.spec = roomToySpec(toyBox, d.toy, q[0], st.room);
      }
      if (d.spec) placeToy(d.toy, d.spec.pos[0]);
      return;
    }
    if (d.mode === "draw") {
      if (ev) {
        const q = worldAt(ev.clientX, ev.clientY);
        if (q) d.end = clampToRoom(q, st.room);
      }
      place(pieceFromDrag(st.kind, d.start, d.end, st.kinds, { shift: Boolean(ev?.shiftKey) }));
    } else if ((d.mode === "move" || d.mode === "handle") && d.spec) {
      const f = d.mode === "move" ? { pos: d.spec.pos } : { pos: d.spec.pos, angle: d.spec.angle, length: d.spec.length };
      if (d.mode === "handle") {
        if (Number.isFinite(d.spec.size)) f.size = d.spec.size;
        if (Number.isFinite(d.spec.power)) f.power = d.spec.power;
      }
      movePiece(d.pid, f);
    }
  }

  window.addEventListener(
    "pointerup",
    (ev) => {
      if (!st.building || !st.drag) return;
      stop(ev);
      endDrag(ev);
    },
    { capture: true }
  );
  window.addEventListener(
    "pointercancel",
    (ev) => {
      if (!st.building || !st.drag) return;
      endDrag(ev, true);
    },
    { capture: true }
  );
  window.addEventListener(
    "contextmenu",
    (ev) => {
      if (st.building && onCanvas(ev)) stop(ev);
    },
    { capture: true }
  );

  // ---- Wheel and keys: scroll along the room ---------------------------------

  window.addEventListener(
    "wheel",
    (ev) => {
      if (!onCanvas(ev) || !scroll.active || ev.ctrlKey) return;
      if (!st.building && (input?.buttons & BTN.ACT) !== 0) return; // the wheel sets the depth while acting
      stop(ev);
      const unit = ev.deltaMode === 1 ? 16 : ev.deltaMode === 2 ? window.innerHeight : 1;
      const dx = ev.deltaX * unit;
      const dy = ev.deltaY * unit;
      const wide = scroll.maxX - scroll.minX > 1e-4;
      const tall = scroll.maxY - scroll.minY > 1e-4;
      const k = (WHEEL_VIEWS_PER_100PX * st.viewW) / 100;
      if (Math.abs(dx) > Math.abs(dy)) scroll.scrollBy(dx * k, 0);
      else if (wide && !ev.shiftKey) scroll.scrollBy(dy * k, 0);
      else if (tall) scroll.scrollBy(0, -dy * k);
    },
    { capture: true, passive: false }
  );

  window.addEventListener(
    "keydown",
    (ev) => {
      const t = ev.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      if (ev.ctrlKey || ev.altKey || ev.metaKey) return;
      const k = ev.key;
      if (!st.rangeOn && scroll.active && (k === "ArrowLeft" || k === "ArrowRight" || k === "ArrowUp" || k === "ArrowDown")) {
        const sx = k === "ArrowLeft" ? -1 : k === "ArrowRight" ? 1 : 0;
        const sy = k === "ArrowDown" ? -1 : k === "ArrowUp" ? 1 : 0;
        scroll.scrollBy(sx * st.viewW * 0.35, sy * st.viewH * 0.35);
        stop(ev);
        return;
      }
      if ((k === "f" || k === "F") && !st.rangeOn) {
        const worn = st.room?.toys?.body;
        if (worn?.rocket === "ready" || worn?.rocket === "burn" || burning) {
          if (!ev.repeat) burnToy(true);
          stop(ev);
          return;
        }
      }
      if (!st.building) return;
      if (k === "Escape") {
        if (hud.helpOpen || hud.settingsOpen) return;
        if (st.drag) endDrag(null, true);
        else if (st.selected >= 0) select(-1);
        else exitBuild();
        stop(ev);
      } else if (k === "Delete" || k === "Backspace") {
        if (st.selected >= 0) removePiece(st.selected);
        stop(ev);
      } else if ((k === "[" || k === "]") && st.selected >= 0) {
        // A smaller or a bigger selected piece, one step (the size grip does the same)
        const sel = pieceById(st.selected);
        if (sel) {
          const [lo, hi] = tuneLimits(st.room?.tune || null).size;
          const next = Math.min(hi, Math.max(lo, pieceSize(sel) * (k === "]" ? 1.25 : 0.8)));
          movePiece(sel.id, { size: Math.round(next * 100) / 100 });
        }
        stop(ev);
      } else if (k >= "1" && k <= String(PIECE_UI.length) && k.length === 1) {
        chooseKind(PIECE_UI[Number(k) - 1].kind);
        stop(ev);
      }
    },
    { capture: true }
  );
  window.addEventListener(
    "keyup",
    (ev) => {
      if ((ev.key === "f" || ev.key === "F") && burning) {
        burnToy(false);
        stop(ev);
      }
    },
    { capture: true }
  );
  window.addEventListener("blur", () => burnToy(false));

  // "Find Boop" and the view reset: the view follows Boop again.
  if (scene.framing) {
    const origReset = scene.framing.resetToFit.bind(scene.framing);
    scene.framing.resetToFit = (reason) => {
      origReset(reason);
      if (!st.building) scroll.follow();
    };
  }

  // ---- The wire --------------------------------------------------------------

  const origHello = connection.onHello;
  connection.onHello = (hello) => {
    origHello?.(hello);
    toyBox = hello?.range?.toybox || null;
    toyView.setBox(toyBox);
    pieces3d.toyKit.scale = roomScale(toyBox);
    if (hello?.room && Array.isArray(hello.room.min) && Array.isArray(hello.room.max)) {
      st.startW = hello.room.max[0] - hello.room.min[0];
      st.startH = hello.room.max[1] - hello.room.min[1];
    }
    st.room = null;
    st.pieces = [];
    st.viewKey = "";
    scroll.reset();
    scene.setScroll?.(0, 0);
    if (st.building) exitBuild();
    // Restore the build of this browser once per page load (a reconnect keeps the server's build).
    if (!st.restoreChecked) {
      st.restoreChecked = true;
      const save = parseSave(storage?.getItem(SAVE_KEY) ?? null);
      if (save && !isEmptySave(save, st.startW, st.startH)) {
        st.restorePending = true;
        send({ cmd: "restore_build", room: save.room, pieces: save.pieces })
          .catch(() => {})
          .finally(() => {
            st.restorePending = false;
          });
      }
    }
  };

  const origScene = connection.onScene;
  connection.onScene = (sceneMsg) => {
    origScene?.(sceneMsg);
    if (!sceneMsg) return;
    if (sceneMsg.range && typeof sceneMsg.range.on === "boolean") st.rangeOn = sceneMsg.range.on;
    // The room's pieces and toys stay in the room: the Range shows only its own (server/toy_backend.py)
    pieces3d.group.visible = !st.rangeOn;
    let changed = false;
    if (sceneMsg.room && Array.isArray(sceneMsg.room.min) && Array.isArray(sceneMsg.room.max)) {
      st.room = sceneMsg.room;
      if (sceneMsg.room.kinds) st.kinds = sceneMsg.room.kinds;
      if (scene.setLiveRoom(sceneMsg.room.min, sceneMsg.room.max)) {
        pieces3d.setDepth(sceneMsg.room.min[2], sceneMsg.room.max[2]);
        audio?.setRoomBounds?.(sceneMsg.room.min, sceneMsg.room.max);
        st.viewKey = "";
      } else {
        pieces3d.setDepth(sceneMsg.room.min[2], sceneMsg.room.max[2]);
      }
      changed = true;
    }
    if (st.room) pieces3d.setTune(st.room.tune || null, st.room);
    if (Array.isArray(sceneMsg.pieces)) {
      st.pieces = sceneMsg.pieces;
      pieces3d.sync(st.pieces, st.kinds);
      if (st.selectOnScene >= 0 && pieceById(st.selectOnScene)) select(st.selectOnScene);
      else if (st.selected >= 0 && !pieceById(st.selected)) select(-1);
      else pieces3d.setSelected(st.selected);
      changed = true;
    }
    if (changed) {
      saveSoon();
      const key = trayKey();
      if (key !== st.trayKey) hud._renderTools?.();
    }
  };

  /** The tray shows the room size and the piece count: render it again only when they change. */
  function trayKey() {
    const r = st.room;
    if (!r) return "none";
    const w = (r.max[0] - r.min[0]).toFixed(2);
    const h = (r.max[1] - r.min[1]).toFixed(2);
    return `${st.building}|${w}|${h}|${st.pieces.length > 0}|${scroll.active}|${JSON.stringify(r.toys || null)}`;
  }

  function saveSoon() {
    if (!storage || st.restorePending || !st.room) return;
    const save = buildSaveFromScene({ room: st.room, pieces: st.pieces });
    if (!save) return;
    const text = JSON.stringify(save);
    if (text === st.lastSave) return;
    st.lastSave = text;
    try {
      if (isEmptySave(save, st.startW, st.startH)) storage.removeItem(SAVE_KEY);
      else storage.setItem(SAVE_KEY, text);
    } catch {
      // storage full or blocked: the build stays for this session
    }
  }

  const origReply = connection.onReply;
  connection.onReply = (reply) => {
    const seq = Number(reply?.seq) >>> 0;
    if (mySeqs.has(seq)) {
      mySeqs.delete(seq);
      return; // this module's own promise handles it
    }
    origReply?.(reply);
  };

  const origEvent = state.onEvent;
  state.onEvent = (ev, snap) => {
    origEvent?.(ev, snap);
    if (ev?.type !== EVENT_TYPE.IMPACT && ev?.type !== EVENT_TYPE.PROP_IMPACT) return;
    const pid = pieceIdOfParty(ev.b) >= 0 ? pieceIdOfParty(ev.b) : pieceIdOfParty(ev.a);
    if (pid >= 0) pieces3d.onImpact(pid, ev.magnitude);
  };

  // ---- The view window and the scroll, per frame ------------------------------

  /** The view window: the start room, wider while the fit stays held by the height (a wide screen). */
  function refreshViewWindow() {
    const fr = scene.framing;
    const safe = fr?.safe;
    const vMin = scene.viewMin;
    const vMax = scene.viewMax;
    const rMin = scene.roomMin;
    const rMax = scene.roomMax;
    const key = safe
      ? `${safe.left}|${safe.top}|${safe.right}|${safe.bottom}|${safe.width}|${safe.height}|${rMin}|${rMax}|${vMin}|${vMax}`
      : `none|${rMin}|${rMax}`;
    if (key === st.viewKey) return;
    st.viewKey = key;
    const startW = vMax[0] - vMin[0];
    const startH = vMax[1] - vMin[1];
    const liveW = rMax[0] - rMin[0];
    let viewW = startW;
    if (safe && liveW > startW + 1e-6) {
      const cx = (vMin[0] + vMax[0]) * 0.5;
      const fitFor = (w) =>
        computeCameraFit({
          roomMin: [cx - w * 0.5, vMin[1], vMin[2]],
          roomMax: [cx + w * 0.5, vMax[1], vMax[2]],
          width: safe.width,
          height: safe.height,
          safe,
          boopHeight: fr.boopHeight,
        });
      const base = fitFor(startW);
      const same = (f) =>
        f && base && Math.abs(f.pos[1] - base.pos[1]) < 1e-4 && Math.abs(f.pos[2] - base.pos[2]) < 1e-4;
      if (base) {
        let lo = startW;
        let hi = liveW;
        if (same(fitFor(hi))) {
          lo = hi;
        } else {
          for (let i = 0; i < 16; i++) {
            const mid = (lo + hi) * 0.5;
            if (same(fitFor(mid))) lo = mid;
            else hi = mid;
          }
        }
        viewW = lo;
      }
    }
    st.viewW = viewW;
    st.viewH = startH;
    scroll.setLimits(viewW, startH, rMin, rMax);
  }

  function boopCentre() {
    if (!scene._hasComPos) return null;
    return [scene._comPos[0], scene._comPos[1]];
  }

  function updateBodyToys(dt) {
    const worn = st.rangeOn ? null : st.room?.toys?.body || null;
    const ev = bodyToys.setState(worn);
    if (ev.pop) toySound.toy("pop");
    if (ev.burn) toySound.toy("burn");
    const busy = worn && (worn.balloons === "lift" || worn.rocket);
    if (!busy && !bodyToys.stats().shreds) {
      bodyToys.hide();
      return;
    }
    const pil = state.currSnap?.pilot || null; // the rocket's fuel (server/range_pilot.py)
    bodyToys.setFuel(pil ? pil.fuel : 1, 1);
    bodyToys.update(dt, bodyCentres(), st.room ? Number(st.room.max[1]) : null);
  }

  /** Call once per animation frame. */
  function update(nowMs) {
    const now = Number.isFinite(nowMs) ? nowMs : performance.now();
    const dt = st.lastFrameMs > 0 ? Math.min(0.1, Math.max(0, (now - st.lastFrameMs) / 1000)) : 1 / 60;
    st.lastFrameMs = now;
    if (st.room) refreshViewWindow();

    if (st.building && st.drag && st.pointer && canvas && st.drag.mode !== "pan") {
      // Edge auto-scroll while the player drags near the left or right edge.
      const r = canvas.getBoundingClientRect();
      const x = st.pointer[0];
      const dir = x < r.left + EDGE_PX ? -1 : x > r.right - EDGE_PX ? 1 : 0;
      if (dir !== 0 && scroll.active) scroll.scrollBy(dir * EDGE_VIEWS_PER_S * st.viewW * dt, 0);
    }
    const d = st.drag;
    if (d && d.pendingFields && performance.now() - d.sentMs >= MOVE_SEND_MS) {
      sendMoveSoon(d, d.pendingFields);
    }

    if (!st.building && scroll.mode === "manual") {
      const acting = (input?.buttons & BTN.ACT) !== 0;
      if (acting || (scene.derivedComSpeed || 0) > FOLLOW_AGAIN_MPS) scroll.follow();
    }
    const pos = scroll.step(dt, boopCentre(), !st.building);
    scene.setScroll(pos.x, pos.y);
    pieces3d.update(dt);
    updateBodyToys(dt);
    if (st.building) updateHallMap();
    if (scroll.active !== st.wheelScrolls) setWheelHint(scroll.active);
  }

  /** The controls line under the play space: in a larger room the wheel scrolls. */
  function setWheelHint(scrolls) {
    st.wheelScrolls = scrolls;
    st.trayKey = "";
    hud._renderTools?.();
    if (typeof document === "undefined") return;
    for (const span of document.querySelectorAll(".controls-hint span")) {
      const strong = span.querySelector("strong");
      if (!strong || strong.textContent !== "Wheel") continue;
      span.lastChild.textContent = scrolls ? " Scroll / Depth (Ctrl: Zoom)" : " Depth / Zoom";
    }
  }

  const api = {
    update,
    enter: enterBuild,
    exit: exitBuild,
    chooseKind,
    getState: () => ({
      building: st.building,
      kind: st.kind,
      selected: st.selected,
      hover: st.hover,
      room: st.room ? { min: st.room.min.slice(), max: st.room.max.slice() } : null,
      pieces: st.pieces.map((p) => ({ ...p })),
      view: { w: st.viewW, h: st.viewH },
      scroll: {
        x: scroll.x,
        y: scroll.y,
        vx: scroll.vx,
        vy: scroll.vy,
        mode: scroll.mode,
        minX: scroll.minX,
        maxX: scroll.maxX,
        minY: scroll.minY,
        maxY: scroll.maxY,
        peakSpeed: scroll.peakSpeed,
        active: scroll.active,
      },
      saved: storage?.getItem(SAVE_KEY) ?? null,
      // The toy box in the room: owned and used (SCENE.room.toys), the ghost and the toy bodies
      toys: st.room?.toys ? JSON.parse(JSON.stringify(st.room.toys)) : null,
      toyGhost: pieces3d.ghost?.toy || null,
      bodyToys: bodyToys.stats(),
      toyBodies: [...pieces3d.entries.values()].filter((e) => e.toy).length,
    }),
    /** World point (front plane) under a screen point, for tests. */
    worldAt,
    /** Screen point of a world point on the front plane, for tests. */
    screenAt: (x, y) => scene.projectToScreen(x, y, pieces3d.frontZ),
    scrollTo: (x, y) => scroll.scrollTo(x, y),
    /** Put a piece as the mouse does (for tests): {kind, pos, angle, length, size?, power?}. */
    place: (spec) => place(spec),
    /**
     * The handle points of a piece (for tests): [end 0, end 1, size grip, strength tip], each
     * [x, y] or null. `extra` (such as {size: 4}) gives where they are at another size or power.
     */
    handles: (id, extra = null) => {
      const p = pieceById(id);
      return p ? handlePoints({ ...p, ...(extra || {}) }, st.kinds, st.room?.tune || null, st.room) : null;
    },
    follow: () => scroll.follow(),
    segmentKinds: [...SEGMENT_KINDS],
  };
  try {
    window.__squishyBuild = api;
  } catch {
    // no window (tests)
  }
  return api;
}
