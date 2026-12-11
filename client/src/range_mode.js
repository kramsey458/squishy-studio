/**
 * The Range in the page (docs/RANGE.md, docs/PROTOCOL.md section 10).
 *
 * - One button enters the Range and leaves it. On the Range the whole canvas belongs to it: the
 *   toys, the orbit and the zoom of the room do not act.
 * - A stage opens on a still frame of its whole rig for 1.0 s, then a 0.25 s cross-fade to the
 *   still launcher view. A click or a key skips it. Tab (held) shows the whole rig.
 * - Aim: press on Boop or the launcher and drag; let go to fire. Boop flies along the line of the
 *   drag, always forward: drag back as a sling, or drag toward where he should go. The press seats
 *   him in the launcher at once (also in the stage intro, which it skips) and brings the view back to
 *   him at the same zoom. A full pull is a drag of 37 percent of the page's 16:9 height (page pixels,
 *   the same at every zoom), and an arrow shows his true first metres. The pointer may leave the page
 *   while the button is down. A right click cancels. The aim gauge (range_gauge.js) shows the angle
 *   on a dial and the pull on a meter, with the last shot's marks.
 * - The planning view (before a launch): a drag in open space pans, the wheel zooms round the
 *   pointer (during the aim round the launcher), A/D, W/S or the arrows pan (during the aim too),
 *   and Space or "Back to Boop" brings the view back. Only the player moves it (range_logic
 *   PlanView). The flight keeps the width that he chose. After the run the keys and a drag pan the
 *   look (range_pan.js); "Back to Boop" brings it back. A tab at each page edge with more stage to
 *   see pans that way while it is held.
 * - In the air: hold the left button or Space to spread, let go to tuck.
 * - The run card: one line, the pay with up to two one-click buys, Again (Space or R) or Next
 *   (Space or Enter after a clear). After the player looks away from Boop under the card, Space
 *   first brings the view back (as before the launch); the card's buttons then show R and Enter.
 * - In flight the camera follows Boop in x and y with a critically damped spring. It never shakes,
 *   rolls, zooms or pans on its own (client/src/range_logic.js).
 * - No text over the play space: the stage name, the launchers and the materials sit in a strip
 *   at the top edge; the card shows only after the run.
 * - The wallet: the Range carries all pay (the play room pays nothing). The server's wallet
 *   (SCENE.range.wallet, server/range_wallet.py) pays each run; the money pill, the motes and the
 *   side log come from client/src/range_money.js. The browser keeps the save (SAVE_KEY) and sends
 *   it back with range_restore once per page load.
 * - Hooks: window.__squishyRange (tests and the proofs).
 */

import { EVENT_TYPE, FAR_FLAG, SNAP_FLAG } from "./protocol.js";
import { createWreckCard, wreckLine, wreckPlaces } from "./wreck_card.js";
import { wreckRecord } from "./wreck_view.js";
import { FarCam, HERO, PuffSpring, StretchSpring, fmtDistance, heroLift, heroSize, makeFarLayout } from "./range_far.js";
import { smashNews, zoneNews } from "./range_zones.js";
import { mountMoneyPill, mountSideLog, usualPay } from "./range_money.js";
import { mountPayout, payoutPlan, payoutPoints } from "./range_payout.js";
import { RangeView } from "./range_view.js";
import { FlightTopBar } from "./range_flight_ui.js";
import { RangeSound } from "./range_sound.js";
import { RangeReplay } from "./range_replay.js";
import { LookPan, PAN_TAB, createPanTabs, planEdges } from "./range_pan.js";
import { createAimGauge, ghostPull } from "./range_gauge.js";
import { createShop, shopModel } from "./range_shop.js";
import { readoutModel } from "./hurt_readout.js";
import { createHurtReadout } from "./hurt_readout_view.js";
import { createMeters } from "./range_meters.js";
import { cardMedalsModel, createGoals, crewArt, GOALS_UI, goalsModel, medalArt, newCrew, newMedals } from "./range_goals.js";
import { RANGE_CSS, dressRangeUi } from "./range_look/ui.js";
import { ToyBox } from "./toybox.js";
import { ToyboxView } from "./toybox_view.js";
import { Machine } from "./machine.js";
import { MachineView } from "./machine_view.js";
import { MachineTour } from "./machine_tour.js";
import { BodyToysView } from "./body_toys_view.js";
import { BoopCam } from "./boop_cam.js";
import { createRunUi } from "./range_run.js";
import { RunMarks, paintOf } from "./run_marks.js";
import { TrackFlags, createTrackPicks } from "./track_picks.js";
import { FlightHints } from "./flight_hints.js";
import { FirstFive, PullHint, createTownChip, hintSpot } from "./first_five.js";
import {
  BoopTrack,
  matrixSize,
  FOLLOW,
  PLAN,
  PlanView,
  RangeContactGate,
  ScrollCamera,
  ScrollTarget,
  applyMatrix,
  farFor,
  frameAt,
  goalSign,
  pressAims,
  rangeLoopLevels,
  restAngleFor,
  aimFromDrag,
  boopMarkAlpha,
  dragFullPx,
  homeFrame,
  LENS,
  cameraDistance,
  cardModel,
  cardSide,
  cardKeys,
  dollars,
  payWord,
  resumeLevel,
  introAt,
  sparks,
  stageFrames,
  ghostKind,
  groundUnder,
  TRACK,
  wallBoxes,
  LONG,
  RestSettle,
  isLongRow,
  longFlightHome,
  longFrames,
  shortFrames,
} from "./range_logic.js";

const FOV = 22; // a long lens: the rig reads as a side view, with little perspective on its depth
const NEAR_FRAC = 0.3; // the near plane at this part of the camera's distance (nothing is nearer)
const CUT_FADE_S = 0.12; // Again: a short cross-fade from the flight's last picture to the launcher view
// The planning view's keys: the way each one pans the view ([x, y]: right, up)
/** The keys of his acts on a stage (server/range_acts.py): held. */
const ACT_KEYS = Object.freeze({ KeyA: "curl", KeyS: "brace" });
/** The tip keys of the steered flight (server/range_pilot.py): held. Each also spreads him. */
const PITCH_KEYS = Object.freeze({ ArrowUp: 1, ArrowDown: -1 });
/** The burn keys: the rocket on his back burns while one is down. */
const BURN_KEYS = Object.freeze(["KeyF", "ArrowRight"]);
const PAN_KEYS = Object.freeze({
  KeyA: [-1, 0],
  ArrowLeft: [-1, 0],
  KeyD: [1, 0],
  ArrowRight: [1, 0],
  KeyW: [0, 1],
  ArrowUp: [0, 1],
  KeyS: [0, -1],
  ArrowDown: [0, -1],
});
const EV = Object.freeze({ START: 1, END: 2, BOUNCE: 3, VOID: 4, HIT: 5, GAVE: 6, LOAD: 7, LAUNCHED: 8 });
const MATERIALS = Object.freeze([
  { id: 0, name: "Jelly" },
  { id: 1, name: "Gummy" },
  { id: 2, name: "Rubber" },
  { id: 3, name: "Dough" },
]);
const MATERIAL_COLOURS = Object.freeze(["#38d9a9", "#ff7f5c", "#4f86f7", "#f0be67"]);
// The card names the Band Crew's next level from this share of the way to it (range_goals.js crewModel)
const CREW_NEAR_SHARE = 0.75;
const SAVE_KEY = "squishy_range_v1"; // the wallet's save blob and the records (docs/PROTOCOL.md section 10.7)

function storage() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function readSave() {
  try {
    const v = JSON.parse(storage()?.getItem(SAVE_KEY) || "null");
    return v && typeof v === "object" ? v : null;
  } catch {
    return null;
  }
}

function writeSave(v) {
  try {
    storage()?.setItem(SAVE_KEY, JSON.stringify(v));
  } catch {
    // private window or full storage: the Range plays on with no save
  }
}

// The look of the bar, the card, the stage list and the loadout panel: client/src/range_look/ui_css.js
const CSS = RANGE_CSS;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function btn(text, cls = "rg-btn", id = "") {
  const b = el("button", cls, text);
  b.type = "button";
  if (id) b.id = id;
  return b;
}

/**
 * @param {{connection: any, state: any, scene: any, hud: any, canvas: HTMLCanvasElement, audio?: any, roomBuild?: any}} deps
 */
export function mountRange({ connection, state, scene, canvas, audio, roomBuild }) {
  const view = new RangeView(scene);
  const cam = new ScrollCamera();
  const camTarget = new ScrollTarget();
  const track = new BoopTrack(); // the flight camera's estimate of Boop's motion (fed with each snapshot)
  const settle = new RestSettle(); // a long course: the view settles on Boop after the run
  const plan = new PlanView(); // the planning view before a launch (only the player moves it)
  const look = new LookPan(); // the look after the run (range_pan.js; only the player moves it)
  const farCam = new FarCam(); // the Far Field's view: it grows with his speed and his height (range_far.js)
  const stretch = new StretchSpring(); // the Far Field: the drawn stretch of his body
  const puff = new PuffSpring(); // the Far Field: TENSE puffs him up (range_far.js PUFF)
  const replay = new RangeReplay(); // KeyV deterministic half-speed still-camera replay
  const sound = new RangeSound(audio);
  // The Boop cam (client/src/boop_cam.js): a still round window that always shows him large on his
  // track. It draws after the page's main picture, through the same grade
  const boopCam = new BoopCam({ scene: scene.scene, renderer: scene.renderer, canvas });
  if (view.look) view.look.afterPost = (post) => boopCam.draw(post);
  // The wrecking courses: one short sound for a group of breaks. A burst or a break is also a big
  // moment for the Boop cam's rim
  view.wreck.sound = Object.create(sound, {
    wreck: {
      value: (kind, mat, k) => {
        sound.wreck(kind, mat, k);
        if (s.phase === "flight") boopCam.moment(kind === "burst" ? 1 : kind === "break" ? Number(k) || 0.5 : 0);
      },
    },
  });
  const contactGate = new RangeContactGate(); // Boop's contact sounds on the Range (RANGE_SOUND)
  // The toy box: the Build step at the launcher (client/src/toybox.js, server/toybox.py)
  const toyView = new ToyboxView(view);
  const toys = new ToyBox({
    send: (c) => send(c),
    world: (ev) => pointerWorld(ev),
    rigX: () => s.rigX,
    rigY: () => rigY(),
    view: toyView,
    sound: (kind) => sound.toy(kind),
    onPick: () => plan.toFloor(), // a toy in the hand: the view shows the track (stages 5 and 6)
    // A toy that he owns none of: its shelf in the Shop (client/src/range_shop.js)
    openShop: (key) => {
      drawer.hidden = true;
      shop.open(key);
    },
  });
  // His machine on his track (client/src/machine.js, server/machine.py): the Build step on the track
  const machineView = new MachineView(view);
  machineView.sound = sound; // the contraption: a tick for each spark, a clunk for each part it fires
  machineView.onSfx = (kind) => {
    if (kind === "fire" && s.phase === "flight") boopCam.moment(0.6); // a wired chain fires: the Boop cam's rim warms
  };
  const tour = new MachineTour(); // after a run on his track: one pan along the whole machine
  const machine = new Machine({
    send: (c) => send(c),
    world: (ev) => pointerWorld(ev),
    rigX: () => s.rigX,
    rigY: () => rigY(),
    view: machineView,
    canvas,
    sound: (kind) => sound.toy(kind),
    best: () => s.fieldBestM,
    pan: (dxPx) => plan.drag(dxPx, 0, canvas.clientWidth || window.innerWidth),
    lookAt: (x) => {
      plan.gx = x;
      plan.clampGoal();
    },
    home: () => plan.goHome(), // (the first five: back to Boop after the hinted piece is down)
    viewSpan: () => {
      const f = plan.frame;
      return f ? [f.cx - 0.5 * f.w, f.cx + 0.5 * f.w] : null;
    },
    openShop: (key) => {
      drawer.hidden = true;
      shop.open(key);
    },
  });
  /** The Build step of now: his machine on his track, else the toy box of a stage. */
  const builder = () => (machine.active ? machine : toys);
  // His track's start view (trackFrames). 22 m wide (was 26): Boop at the sling is a bit larger. Not
  // narrower: the sling's post would meet the top bar. The ground stays over the tray (a click on a
  // ghost on the ground must not hit the tray). The flight view grows from it on its spring
  // (range_far.js FarCam): no zoom step at the release
  const TRACK_VIEW = Object.freeze({ w: 22, floorQ: 0.27, leftQ: 0.2 });
  // After a run on his track the view rests on him this long before the machine's tour pans away
  const REST_HOLD_MS = 4000;
  // The balloons and the rocket on Boop (client/src/body_toys_view.js), from the view's part centres
  const bodyToys = new BodyToysView(view.group, 1);
  // The marks of a run's powers on his body (client/src/run_marks.js)
  const runMarks = new RunMarks(view.group);
  const runEndListeners = new Set();

  const s = {
    hello: null,
    on: false,
    phase: "off",
    level: 0,
    course: "",
    coursesOpen: [], // the long courses that his clears opened (SCENE.range.courses_open)
    freeKit: false,
    glide: 0,
    fieldBestM: 0,
    runHurt: false, // SCENE.range.run.hurt: a part gave out in this run
    levelsOpen: 1,
    launcher: "sling",
    launchers: ["sling"],
    kit: null,
    broken: [],
    met: [],
    damage: {},
    bestGoal: {},
    lastRun: null,
    lastRunId: -1,
    lastToys: null, // the toys on the course of the last run (the card's strip)
    meters: null, // SCENE.range.meters (server/range_meters.py)
    runHardest: null, // the run's hardest hit so far (the band's thin tick)
    wallet: null, // SCENE.range.wallet
    money: 0,
    paidFor: -1, // the run whose pay went to the pill
    apex: null, // the top of the flight (world x, y): the airtime pay leaves it
    usualPay: 0, // the usual pay of a run, in cents (a larger pay sends more motes)
    medalsFor: -1, // the run whose new medals had their cue
    cardGoalsKey: "", // what the card's goal part shows (it draws again only on a change)
    restoreChecked: false,
    preset: 1,
    rigX: 0,
    intro: null, // {t0, skipped, captured}
    overview: false,
    frames: null,
    framesKey: "",
    topFrac: 0,
    bandH: 0,
    lastHitAt: null,
    aim: null,
    pan: null, // {id, x0, y0, x, y, moved}: a drag in open space (the planning view)
    panKeys: new Set(), // the pan keys held now (the planning view, and the look after the run)
    tabDir: 0, // an edge tab held now: -1 left, 1 right (range_pan.js)
    lookAway: false, // under the card: the player looked away from Boop (Space brings the view back)
    resumeStage: false, // a save was restored: the Range opens at its newest open stage (resumeLevel)
    tabPulse: false, // a stage opened with its first goal past the start view's edge: that tab pulses once
    restAngle: 30,
    restAngles: {}, // "level|launcher" -> the last aim there (a stage never takes over another's angle)
    restKey: "",
    ghost: null,
    hold: false,
    keyHold: false,
    pitchKeys: new Set(), // the tip keys down now (Up, Down)
    pitchV: 0, // the tip the server has: -1, 0, 1
    arrowHold: false, // a tip key spreads him (the server's hold) while no Space is down
    burnKeys: new Set(), // the burn keys down now (F, Right)
    burn: false, // the burn the server has
    heldLaunch: false, // the Space key was down at the launch: the server holds the spread from the start
    far: null, // the Far Field's layout (HELLO.range.far, range_far.js makeFarLayout)
    farAt: null, // the Far Field's state of the drawn snapshot (EXT_RANGE_FAR), or null
    farBody: null, // {ox, oy, s, dx, dy, g, lift}: the solver's frame in the world, his drawn stretch and size, or null
    farBig: 1, // his drawn size in flight now (range_far.js HERO)
    farCut: 0, // on a part of his machine: how much lower the point of his growth is (machine_view.js supportUnder)
    farRail: 0, // 1 while he rides a rail, smoothed: the point of his growth is then his centre
    farDir: [1, 0], // the line of his stretch (a unit vector)
    farPrev: { touch: false, water: false, catch: false, rail: false, vy: 0 },
    railLine: null, // {x, y, deg}: the rail as he rides it (the launch's own line)
    tense: false, // TENSE, the Far Field's third body move (the S key)
    keyTense: false,
    airKey: false, // the air key (D) is down in flight: input.js sends it (server/body2_air.py)
    acts: { curl: false, brace: false }, // Boop's acts on a stage (the A and S keys, held: server/range_acts.py)
    com: [0, 0, 0],
    vel: [0, 0, 0],
    hasCom: false,
    lastMs: 0,
    cardFor: -1,
    lastSpark: new Float64Array(7),
    overrideOn: false,
    saved: null,
    samples: [],
    sampling: false,
    launchedAt: -1,
    rawVel: [0, 0, 0],
    fired: null, // the last launch sent: {pull, angleDeg, launcher}
    cutFade: null, // {t0}: the Again cross-fade
    builtLevel: -1,
    builtKey: "",
    restH: 0,
    audioRec: null,
    aimSending: false,
    aimQueued: null,
    aimLastSentKey: "",
    aimHistory: [], // [{seq, launcher, angleDeg, pull}] for 1:1 snapshot-to-pouch/plate sync
    debugCam: null, // test/proof hook only: {pos:[x,y,z], target:[x,y,z], fov?}
    runmode: null, // SCENE.range.runmode (server/range_run.py RunMode.to_json)
    runMeta: null, // SCENE.range.runmode.meta: what stays between runs (the browser's save keeps it)
  };

  // ---- DOM ------------------------------------------------------------------
  const style = el("style");
  style.textContent = CSS;
  document.head.appendChild(style);

  const enterBtn = btn("The Range ›", "rg-btn rg-enter", "btn-range");
  enterBtn.title = "Launch Boop through hand-made stunt rigs";

  const strip = el("div", "rg-strip");
  strip.hidden = true;
  const backBtn = btn("‹ Room", "rg-btn", "btn-range-back");
  backBtn.style.pointerEvents = "auto";
  const stagesBtn = btn("Stages", "rg-btn", "btn-range-stages");
  stagesBtn.style.pointerEvents = "auto";
  const fieldBtn = btn("Your Track", "rg-btn", "btn-range-field");
  fieldBtn.title = "Your machine on your own track";
  fieldBtn.style.pointerEvents = "auto";
  fieldBtn.hidden = true;
  const stageBox = el("div", "rg-stage");
  const stageName = el("b", "", "");
  const stageGoal = el("span", "", "");
  stageBox.append(stageName, stageGoal);
  const flightUi = new FlightTopBar({ send });
  const launcherGroup = el("div", "rg-group");
  launcherGroup.id = "range-launchers";
  const slingBtn = btn("", "rg-btn", "btn-range-sling");
  slingBtn.append("Sling", el("kbd", "", "1"));
  const cannonBtn = btn("", "rg-btn", "btn-range-cannon");
  cannonBtn.append("Cannon", el("kbd", "", "2"));
  launcherGroup.append(slingBtn, cannonBtn);
  // The planning view's way back: shows only while the view is away from Boop
  const homeBtn = btn("", "rg-btn", "btn-range-home");
  const homeKbd = el("kbd", "", "Space");
  homeBtn.append("Back to Boop", homeKbd);
  homeBtn.hidden = true;
  homeBtn.addEventListener("click", () => (s.phase === "tally" ? look.home() : plan.goHome()));
  const matGroup = el("div", "rg-group");
  matGroup.id = "range-materials";
  const matBtns = MATERIALS.map((m) => {
    const b = btn("", "rg-btn", `btn-range-mat-${m.name.toLowerCase()}`);
    const sw = el("span", "rg-swatch");
    sw.style.background = MATERIAL_COLOURS[m.id];
    b.append(sw, m.name);
    b.addEventListener("click", () => send({ cmd: "set_preset", preset: m.id }));
    return b;
  });
  matGroup.append(...matBtns);
  strip.append(
    backBtn,
    stagesBtn,
    fieldBtn,
    stageBox,
    flightUi.distPill,
    flightUi.moves,
    flightUi.mapWrap,
    el("div", "rg-spacer"),
    homeBtn,
    launcherGroup,
    flightUi.loadout,
    matGroup
  );

  const drawer = el("div", "rg-drawer");
  drawer.hidden = true;
  drawer.id = "range-drawer";

  const card = el("div", "rg-card");
  card.hidden = true;
  card.id = "range-card";
  card.setAttribute("role", "dialog");
  card.setAttribute("aria-label", "Run result");
  const cardLine = el("div", "rg-line", "");
  // The read-out of the run's hurts or of its miss, as facts (hurt_readout.js, SCENE.range.last_run.hurt)
  const readout = createHurtReadout();
  const cardPay = el("div", "rg-pay");
  const payAmt = el("b", "", "");
  const payWallet = el("span", "", "");
  cardPay.append(payAmt, payWallet);
  // The goal ladders on the card: the new medals of the run, and one line for the nearest next medal
  const cardMedals = el("div", "rg-card-medals");
  cardMedals.id = "range-card-medals";
  cardMedals.hidden = true;
  const cardGoal = el("div", "rg-card-goal");
  cardGoal.id = "range-card-goal";
  cardGoal.hidden = true;
  // The Far Field's odometer and what is missing for the Band Crew's next level (a Far Field run)
  const cardCrew = el("div", "rg-card-goal");
  cardCrew.id = "range-card-crew";
  cardCrew.hidden = true;
  const cardBuys = el("div", "rg-buys");
  const cardActions = el("div", "rg-actions");
  const againBtn = btn("", "rg-btn", "btn-range-again");
  const nextBtn = btn("", "rg-btn", "btn-range-next");
  cardActions.append(againBtn, nextBtn);
  // A wrecking course: what broke, the chain and the combo (client/src/wreck_card.js)
  const wreckCard = createWreckCard();
  // What else is open and not tried yet (his track, the first wreck yard, a run): a new player finds
  // each of them on the card, in plain words, with no hunt through the bar
  const cardAlso = el("div", "rg-card-also");
  cardAlso.id = "range-card-also";
  cardAlso.hidden = true;
  card.append(cardLine, wreckCard.el, readout.el, cardPay, cardMedals, cardGoal, cardCrew, cardAlso, cardActions);

  const fade = el("canvas", "rg-fade");
  fade.hidden = true;
  // The quiet sign of the next goal at the edge of the view: a chevron in the goal's colour and a ring
  // that fills as Boop comes near (no text, no number; range_logic GOAL_SIGN)
  const goalEl = el("div", "rg-goal");
  goalEl.innerHTML =
    '<svg viewBox="-15 -15 30 30"><circle r="13" fill="rgba(255,255,255,0.55)" stroke="rgba(60,52,40,0.25)" stroke-width="2"/>' +
    '<circle class="rg-goal-ring" r="13" fill="none" stroke-width="2.6" stroke-linecap="round" transform="rotate(-90)"/>' +
    '<path class="rg-goal-chev" d="M-4,-7 L4,0 L-4,7" fill="none" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const goalRing = goalEl.querySelector(".rg-goal-ring");
  const goalChev = goalEl.querySelector(".rg-goal-chev");
  const RING_LEN = 2 * Math.PI * 13;
  goalRing.setAttribute("stroke-dasharray", `0 ${RING_LEN}`);
  // The solid band at the top: the page's bar and the strip sit on it, and the frames keep the
  // rig and Boop under it (no control over the play space)
  const band = el("div", "rg-band");
  band.hidden = true;
  document.body.append(fade, goalEl, band, enterBtn, strip, drawer, card);
  // The pan's edge tabs and the aim gauge (range_pan.js, range_gauge.js); the gauge's numbers go in the top bar
  const tabs = createPanTabs(document, (d) => (s.tabDir = d));
  const gauge = createAimGauge(document);
  stageBox.after(gauge.readout);
  // The meters of speed and force (range_meters.js): a row of their own in the band, under the strip
  const meters = createMeters(document);
  document.body.append(gauge.el, meters.el, ...tabs.els);
  const hints = new FlightHints(); // the first flight's keycaps beside Boop (no words)
  document.body.append(hints.el);
  // The first five minutes of a new player (client/src/first_five.js). "?start=room" opens the page
  // as before: the room first and the whole game open. A browser under test automation (the e2e
  // checks) also opens as before, unless the page asks for "?first=1".
  const query = new URLSearchParams(window.location.search);
  const startRoom = query.get("start") === "room" || (Boolean(navigator.webdriver) && query.get("first") !== "1");
  const ff = new FirstFive(Boolean(readSave()) || startRoom);
  const pullHint = new PullHint(document); // the ghost pointer of the first pull
  document.body.append(pullHint.el);
  const town = createTownChip(document); // the bar's line to the first place along his track
  // The page opens on his track: no room HUD flashes while the server starts
  if (!startRoom && (ff.active || ff.graduate)) {
    document.body.classList.add("ff-boot");
    setTimeout(() => document.body.classList.remove("ff-boot"), 20000); // (a server that never answers: the room shows)
  }
  // The shop (range_shop.js): its own screen, the Shop button in the top bar, the offer on the run card
  const shop = createShop(document, {
    buy: (key) => send({ cmd: "range_buy", key }),
    wear: (key, level) => {
      if (s.freeKit) {
        if (key === "glide") send({ cmd: "range_kit", glide: level });
        else if (key === "sling_long") send({ cmd: "range_kit", sling: level >= 1 ? 3 : 2 });
        else send({ cmd: "range_kit", [key]: level });
        return;
      }
      send({ cmd: "range_equip", key, level });
    },
    use: (name) => pickLauncher(name),
  });
  stagesBtn.after(shop.button);
  cardActions.before(shop.offer);
  document.body.append(shop.el);
  shop.button.addEventListener("click", () => (drawer.hidden = true));
  // The goal ladders (range_goals.js): the Goals control in the bar, the medals in the Stages list, the page
  const goals = createGoals(document);
  shop.button.after(goals.button);
  document.body.append(goals.el);
  goals.button.addEventListener("click", () => {
    drawer.hidden = true;
    if (shop.isOpen) shop.close();
  });
  goals.strip.addEventListener("click", () => (drawer.hidden = true));
  // Runs with picks (client/src/range_run.js): the Run button, the run's row in the bar, its panels
  const runUi = createRunUi(document, { send: (c) => send(c), preview: (look) => runMarks.preview(look) });
  backBtn.after(runUi.button);
  stageBox.after(runUi.bar);
  // Picks on his track (client/src/track_picks.js): his powers in the bar, the pick, the gold flags
  const tpUi = createTrackPicks(document, { send: (c) => send(c), preview: (look) => runMarks.preview(look) });
  runUi.bar.after(tpUi.bar);
  const tpFlags = new TrackFlags(machineView.group);
  flightUi.distPill.after(town.el);
  runUi.button.addEventListener("click", () => {
    drawer.hidden = true;
    if (shop.isOpen) shop.close();
    if (goals.isOpen) goals.close();
  });
  shop.button.addEventListener("click", () => goals.isOpen && goals.close());

  // The money: the pill in the strip, the payout's motes to it (client/src/range_payout.js), the log
  // under it (client/src/range_money.js)
  const pill = mountMoneyPill(strip);
  pill.el.id = "range-money";
  pill.set(0);
  const payout = mountPayout({ target: () => pill.el, onCents: (cents, last, skipped) => landCents(cents, last, skipped) });
  // The log sits in the top band (the bar's free middle, left of the sound and the settings): its
  // newest line only, so no text hangs over the play space
  const sideLog = mountSideLog(document.body, {
    place: () => {
      const ac = document.querySelector(".hud-top .action-card");
      const r = ac?.getBoundingClientRect();
      if (r && r.width > 0) return { right: Math.max(8, window.innerWidth - r.left + 12), top: r.top + 0.5 * r.height - 9 };
      const p = pill.el.getBoundingClientRect();
      return { right: Math.max(8, window.innerWidth - p.left + 10), top: p.top + 0.5 * p.height - 9 };
    },
  });
  sideLog.el.classList.add("rg-log");
  sideLog.show(false);
  // The bar's look and places, and the loadout panel (range_look/ui.js): no control changes what it does
  const lookUi = dressRangeUi({
    strip,
    drawer,
    backBtn,
    stagesBtn,
    shopBtn: shop.button,
    slingBtn,
    cannonBtn,
    homeBtn,
    launcherGroup,
    matGroup,
    matBtns,
    matColours: MATERIAL_COLOURS,
    loadout: flightUi.loadout,
    card,
    stageBox,
    log: sideLog.el,
    pill,
    replay: () => startReplay(),
  });
  let pillPending = false; // a payout flies: the pill shows less than the wallet
  let pillShown = 0; // the cents that the pill shows while a payout flies
  let payBig = false; // the payout has a first-clear prize: the pill's last pulse is large
  /** The cents of one mote land in the pill. The last mote, or a skip, shows the wallet's money. */
  function landCents(cents, last, skipped) {
    if (!pillPending) return;
    pillShown = Math.min(s.money, pillShown + cents);
    if (last) {
      pillPending = false;
      pill.set(s.money, skipped); // a skip counts nothing: the money shows at once
      pill.pulse(payBig);
    } else {
      pill.set(pillShown);
      if (!pill.el.classList.contains("rm-pulse")) pill.pulse(false);
    }
  }
  // A click or a key ends the payout at once. It takes nothing from the click or the key: R and
  // Space act in the same press. A held key (Space, from the flight) does not count.
  const skipPayout = (ev) => {
    if (pillPending && !ev.repeat) payout.skip();
  };
  window.addEventListener("keydown", skipPayout, { capture: true, passive: true });
  window.addEventListener("pointerdown", skipPayout, { capture: true, passive: true });
  // The same for the pan along his machine (machine_tour.js): the follow takes over from where it is
  const skipTour = (ev) => {
    if (!ev.repeat) {
      s.tourTrace = null;
      tour.stop();
    }
  };
  for (const t of ["keydown", "pointerdown", "wheel"]) window.addEventListener(t, skipTour, { capture: true, passive: true });

  function send(payload) {
    return connection.sendCommand(payload).catch(() => {});
  }

  function layout() {
    const top = document.querySelector(".hud-top");
    const topY = top ? Math.max(0, top.getBoundingClientRect().bottom) : 0;
    enterBtn.style.top = `${Math.round(topY + 10)}px`;
    strip.style.top = `${Math.round(topY + 6)}px`;
    const stripH = strip.hidden ? 0 : strip.getBoundingClientRect().height;
    // The meters' row: always kept in the band while the Range is on (the frames do not jump when
    // the meters show or hide)
    const meterTop = Math.round(topY + 6 + Math.max(36, stripH) + 4);
    meters.el.style.top = `${meterTop}px`;
    const bandH = s.on && s.ffMeters !== false ? meterTop + meters.HEIGHT + 6 : Math.round(topY + 6 + Math.max(36, stripH) + 6);
    band.style.height = `${bandH}px`;
    s.bandH = s.on ? bandH : 0;
    const h = canvas.clientHeight || window.innerHeight;
    s.topFrac = s.on ? Math.min(0.4, bandH / Math.max(1, h)) : 0;
    drawer.style.top = `${bandH + 8}px`;
    card.style.top = `${bandH + 12}px`;
    // The card never runs off the page: a long card scrolls inside, and its actions stay at its foot
    // (ui_css.js .rg-card .rg-actions), so Again and Next are always on screen
    card.style.maxHeight = `calc(100vh - ${bandH + 12 + 12}px)`;
  }

  // ---- Stage data --------------------------------------------------------------
  function levelRow(i = s.level, course = s.course) {
    if (course) return (s.hello?.courses || []).find((c) => c.key === course) || null;
    return s.hello?.levels?.[i] || null;
  }
  function levelCount() {
    return s.hello?.levels?.length || 6;
  }
  function rigY() {
    return scene.roomMin[1];
  }
  function aspect() {
    const w = canvas.clientWidth || window.innerWidth;
    const h = canvas.clientHeight || window.innerHeight;
    return w / Math.max(1, h);
  }
  function frames() {
    const row = levelRow();
    const key = `${s.course || s.level}|${s.rigX}|${aspect().toFixed(4)}|${(s.topFrac || 0).toFixed(4)}`;
    if (!row) return null;
    if (key !== s.framesKey) {
      s.framesKey = key;
      const vm = s.hello?.view_m || [10, 5.625];
      s.frames = stageFrames(row, s.rigX, rigY(), vm, aspect(), s.topFrac || 0);
      // A long course opens at stage 1's zoom at most (range_logic LONG): Boop is the star
      if (isLongRow(row)) {
        const ref = s.hello?.levels?.[0];
        longFrames(s.frames, ref ? stageFrames(ref, s.rigX, rigY(), vm, aspect(), s.topFrac || 0) : null);
        if (row.key === "field") trackFrames(s.frames);
      } else {
        // A short stage: the course fills the page in the flight, Boop as large as it allows (range_logic shortFrames)
        shortFrames(s.frames);
      }
    }
    return s.frames;
  }
  /**
   * His track (server/machine.py): the start view is TRACK_VIEW.w m wide, and the ground stands
   * TRACK_VIEW.floorQ of the height over the page's bottom (over the machine's tray). He sees the
   * first part of his track and his machine there; he aims at the same view.
   */
  function trackFrames(f) {
    const L = f.launcher;
    const [ax, ay] = f.anchor || [L.cx, L.cy];
    const k = Math.max(1, TRACK_VIEW.w / L.w);
    const h = L.h * k;
    const cyK = f.box.y0 - TRACK_VIEW.floorQ * h + 0.5 * h;
    const cy = ay + (cyK - ay) / k;
    L.floorCy += cy - L.cy;
    L.cy = cy;
    // The launcher TRACK_VIEW.leftQ of the width from the left: the track in front of him fills the page
    const cxK = ax + (0.5 - TRACK_VIEW.leftQ) * TRACK_VIEW.w;
    L.cx = Math.max(L.cx, ax + (cxK - ax) / k);
    f.start = k;
    f.fit = Math.max(f.fit, k);
    f.goalHidden = false;
  }
  /** The play view at the player's zoom (range_logic homeFrame and PlanView.widthFor). */
  function homeNow(f) {
    return homeFrame(f, plan.widthFor(f));
  }
  /** Each gear row's tier, from the server (SCENE.range.kit.tiers: one home for the tier values). */
  function gearLevels() {
    const t = s.kit?.tiers || {};
    const tier = (v) => Math.max(0, Math.min(3, Math.round(Number(v) || 0)));
    return { helmet: tier(t.helmet), kneepads: tier(t.kneepads), chestpad: tier(t.chestpad) };
  }
  /** Each launcher's tier marks (0 to 3) from the server's tiers (the cannon's first tier is its level 1). */
  function launcherLevels() {
    const t = s.kit?.tiers || {};
    const marks = (v) => Math.max(0, Math.min(3, Math.round(Number(v) || 0)));
    const slingLv = Math.max(0, Math.min(3, Math.round(Number(s.kit?.sling_level ?? t.sling) || 0)));
    return { sling: slingLv, cannon: marks((Number(t.cannon) || 0) - 1) };
  }
  function partHasGear(i) {
    const lv = gearLevels();
    const name = s.hello?.parts?.names?.[i];
    if (name === "head") return lv.helmet > 0;
    if (name === "torso" || name === "pelvis") return lv.chestpad > 0;
    if (name === "leg_l" || name === "leg_r") return lv.kneepads > 0;
    return false;
  }
  function stageBest() {
    const row = levelRow();
    const out = {};
    if (!row) return out;
    for (const [k, v] of Object.entries(s.bestGoal || {})) {
      const [lv, key] = k.split("/");
      if (lv === row.key) out[key] = v;
    }
    return out;
  }

  // ---- Camera ------------------------------------------------------------------
  const override = {
    apply(camera) {
      if (!s.overrideOn) return false;
      if (s.debugCam) {
        const dc = s.debugCam;
        const fov = Number(dc.fov) || 28;
        if (camera.view?.enabled) camera.clearViewOffset();
        camera.up.set(0, 1, 0);
        camera.position.set(dc.pos[0], dc.pos[1], dc.pos[2]);
        camera.lookAt(dc.target[0], dc.target[1], dc.target[2]);
        if (camera.fov !== fov || Math.abs(camera.near - 0.05) > 0.005 || camera.far < 250) {
          camera.fov = fov;
          camera.near = 0.05;
          camera.far = 320;
          camera.updateProjectionMatrix();
        }
        return true;
      }
      const f = cam.frame;
      const D = cameraDistance(f.h, FOV);
      // The camera sits LENS.liftFrac of the view's height over its centre and looks level; the lens
      // shift (a view offset of the same share of the page's height) keeps the frame on Boop's plane
      const lift = LENS.liftFrac * f.h;
      camera.up.set(0, 1, 0);
      camera.position.set(f.cx, f.cy + lift, D);
      camera.lookAt(f.cx, f.cy + lift, 0);
      const pw = Math.max(1, canvas.clientWidth || window.innerWidth);
      const ph = Math.max(1, canvas.clientHeight || window.innerHeight);
      const oy = LENS.liftFrac * ph;
      const v = camera.view;
      if (!v || !v.enabled || v.fullWidth !== pw || v.fullHeight !== ph || v.offsetX !== 0 || Math.abs(v.offsetY - oy) > 1e-6 || v.width !== pw || v.height !== ph) {
        camera.setViewOffset(pw, ph, 0, oy, pw, ph);
      }
      // The far plane takes in the far layers from any frame (an overview of a 300 m stage too)
      const far = farFor(f.h, FOV, farOn() ? 2600 : undefined); // the Far Field's landmarks stand far behind
      const near = Math.max(0.05, NEAR_FRAC * D);
      if (camera.fov !== FOV || Math.abs(camera.far - far) > 0.5 || Math.abs(camera.near - near) > 0.01) {
        camera.fov = FOV;
        camera.far = far;
        camera.near = near;
        camera.updateProjectionMatrix();
      }
      return true;
    },
  };

  function setOverride(on) {
    if (on === s.overrideOn) return;
    s.overrideOn = on;
    if (on) {
      const v = scene.camera.view;
      s.saved = { fov: scene.camera.fov, far: scene.camera.far, near: scene.camera.near, view: v && v.enabled ? { ...v } : null };
      scene.cameraOverride = override;
      scene.framing?._setArrow?.(null);
      scene.framing?._setFind?.(false);
    } else {
      scene.cameraOverride = null;
      if (s.saved) {
        scene.camera.fov = s.saved.fov;
        scene.camera.far = s.saved.far;
        scene.camera.near = s.saved.near;
        // The room's own lens shift (camera_fit), or none
        const v = s.saved.view;
        if (v) scene.camera.setViewOffset(v.fullWidth, v.fullHeight, v.offsetX, v.offsetY, v.width, v.height);
        else scene.camera.clearViewOffset();
        scene.camera.updateProjectionMatrix();
      }
      scene.camera.up.set(0, 1, 0);
      scene.framing?.resetToFit?.("range_off");
    }
  }

  function startIntro() {
    s.intro = { t0: performance.now(), skipped: false, captured: false };
    const f = frames();
    if (f) cam.cut(f.overview);
  }

  function skipIntro() {
    if (!s.intro) return false;
    s.intro.skipped = true;
    return true;
  }

  function introPhase(nowMs) {
    if (!s.intro) return "done";
    return introAt((nowMs - s.intro.t0) / 1000, s.intro.skipped).phase;
  }

  /** The overview's picture for the cross-fade: render it now and keep it in the fade canvas. */
  function captureOverview() {
    const f = frames();
    if (!f) return;
    cam.cut(f.overview);
    capturePicture();
  }

  /** The picture of the camera's frame now, kept in the fade canvas (the start of a cross-fade). */
  function capturePicture() {
    view.setFrame(cam.cx, cam.w, cam.h, FOV);
    view._updateWorld();
    scene._applyCamera();
    scene.render();
    const src = scene.renderer.domElement;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    fade.width = Math.max(1, Math.round(window.innerWidth * dpr));
    fade.height = Math.max(1, Math.round(window.innerHeight * dpr));
    const g = fade.getContext("2d");
    g.clearRect(0, 0, fade.width, fade.height);
    try {
      g.drawImage(src, 0, 0, fade.width, fade.height);
    } catch {
      // a lost context: no picture, a plain cut
    }
    fade.hidden = false;
    fade.style.opacity = "1";
  }

  function updateCamera(nowMs, dt) {
    const f = frames();
    if (!f) return;
    const ph = introPhase(nowMs);
    if (s.intro) {
      if (ph === "still") {
        cam.cut(f.overview);
        return;
      }
      if (ph === "fade") {
        if (!s.intro.captured) {
          s.intro.captured = true;
          captureOverview();
        }
        const t = introAt((nowMs - s.intro.t0) / 1000, false);
        fade.style.opacity = String(Math.max(0, t.fade));
        cam.cut(homeNow(f));
        return;
      }
      s.intro = null;
      fade.hidden = true;
      cam.cut(homeNow(f));
    }
    if (s.overview) {
      cam.cut(f.overview);
      return;
    }
    if (s.cutFade) {
      const k = (nowMs - s.cutFade.t0) / 1000 / CUT_FADE_S;
      if (k >= 1) {
        s.cutFade = null;
        fade.hidden = true;
      } else fade.style.opacity = String(1 - k);
    }
    if (replay.active) {
      // Half-speed replay keeps the camera completely still (zero tracking, zoom, or shake)
      if (replay.cameraLock) cam.cut(replay.cameraLock);
      return;
    }
    if ((s.phase === "flight" || s.phase === "tally") && farOn()) {
      // The Far Field (range_far.js FarCam): Boop keeps his place on the page, and the view grows
      // smoothly with his speed and his height. No shake, no roll
      const home0 = homeNow(f);
      const e = track.frame(dt, s.com, s.com[1] > f.box.y0 + FOLLOW.airM);
      // His machine seen whole (machine_tour.js): after a run on his track, once the view has rested
      // on him for REST_HOLD_MS (the card shows over him and what he wrecked, then the pan)
      const restNow = s.phase === "tally" && Math.hypot(e.vx, e.vy) < LONG.settleMps;
      if (!restNow) s.restSince = 0;
      else if (!s.restSince) s.restSince = nowMs;
      if (s.tourTrace && restNow && !look.active && nowMs - s.restSince >= REST_HOLD_MS) {
        tour.start(s.tourTrace, s.rigX, f.box.y0, cam.frame, home0);
        s.tourTrace = null;
      }
      if (tour.active) {
        if (s.phase === "tally") {
          cam.cut(tour.step(dt));
          farCam.on = false; // after the tour, the follow starts from where the view is
          return;
        }
        tour.stop();
      }
      const [lx, ly] = s.phase === "tally" ? panDir() : [0, 0];
      if (lx || ly) {
        look.setBase(cam.frame);
        look.keys(lx, ly, dt, f.box, home0.floorCy);
      }
      if (look.active) {
        cam.cut(look.step(dt));
        farCam.on = false; // after the look, the follow starts from where the view is
        return;
      }
      if (!farCam.on) farCam.start(cam.frame, home0, e.x, e.y);
      const rest = s.phase === "tally" && Math.hypot(e.vx, e.vy) < LONG.settleMps;
      cam.cut(farCam.step(dt, home0, f.box.y0, e, rest, view.wreck?.lastBreak?.[0]));
    } else if (s.phase === "flight" || s.phase === "tally") {
      // The flight keeps the width that the player chose (the release does not change the scale)
      const home0 = homeNow(f);
      if (Math.abs(cam.w - home0.w) > 1e-6 || Math.abs(cam.h - home0.h) > 1e-6) cam.cut(home0);
      // The floor low on the page in the flight (each stage: range_logic longFlightHome, shortFrames),
      // and on a long course a lead of a share of the width (range_logic LONG)
      const home = f.long || f.short ? longFlightHome(home0, f.box) : home0;
      camTarget.leadCfg = f.long ? LONG : null;
      // The side scroll (docs/RANGE.md section 8): Boop at about a third of the width with a lead,
      // the height followed only when he would leave the frame; never a shake, roll or zoom
      // The solid pieces ahead brace the scroll (he meets a wall with room behind him for a rebound)
      // His motion for the camera: his drawn place, and the speed of the snapshots at the server's
      // pace (BoopTrack), stepped on real time: the same path at 60 or 10 frames a second
      const walls = wallBoxes(levelRow(), s.rigX, rigY(), s.broken);
      const air = s.com[1] > groundUnder(s.com[0], s.com[1], f.box, walls) + FOLLOW.airM;
      const e = track.frame(dt, s.com, air);
      const g = track.gScreen;
      let t = camTarget.update([e.x, e.y], [e.vx, e.vy], dt, home, f.box, walls, g);
      let minCy = home.floorCy; // the floor frame: the lowest the view goes
      // After the run the player's own look holds the follow (range_pan.js) until it is back
      const [lx, ly] = s.phase === "tally" ? panDir() : [0, 0];
      if (lx || ly) {
        look.setBase(cam.frame);
        look.keys(lx, ly, dt, f.box, home0.floorCy);
      }
      // A long course, after the run: the view settles on Boop at rest, in the middle of the page, at
      // the player's zoom (range_logic RestSettle: a path of its own, then it stays on him)
      const settling = f.long && s.phase === "tally" && !look.active && (settle.on || Math.hypot(e.vx, e.vy) < LONG.settleMps);
      if (look.active) {
        cam.cut(look.step(dt));
        settle.reset(); // after the look, a new settle from where the view is
      } else if (settling && !settle.done) {
        cam.place(settle.update(e, cam, dt, home.h));
      } else {
        if (settling) {
          const p = settle.update(e, cam, dt, home.h);
          t = { x: p.cx, y: p.cy, vx: 0, vy: 0, ay: 0 };
          minCy = Math.min(minCy, p.cy);
        }
        cam.step(t, dt, {
          x: e.x,
          y: e.y,
          vx: e.vx,
          vy: e.vy,
          ay: air ? -(f.long ? camTarget.gEff : g) : 0, // a long course: his own fall (a fan holds him up)
          floorY: f.box.y0 + 0.08,
          minCy,
          catchUp: Boolean(f.long), // the view catches up the launch's lag (range_logic keepAxis)
        });
      }
    } else if (s.phase === "room") {
      // The planning view: where the player put it (the play view until they move it)
      plan.setStage(f);
      // The keys and the edge tabs pan during the aim too: the pull is a drag on the page, it stays
      const [kx, ky] = panDir();
      if (kx || ky) plan.keys(kx, ky, dt);
      cam.cut(plan.step(dt) || homeNow(f));
    } else {
      cam.cut(homeNow(f));
    }
  }

  /** The pan that the player holds now (the keys and an edge tab): [kx, ky], each -1, 0 or 1 (1: right, up). */
  function panDir() {
    let kx = s.tabDir;
    let ky = 0;
    for (const c of s.panKeys) {
      kx += PAN_KEYS[c][0];
      ky += PAN_KEYS[c][1];
    }
    return [Math.sign(kx), Math.sign(ky)];
  }

  /** The sign of the next goal at the edge of the view (in the room and in flight; hidden when it shows). */
  function updateGoalSign() {
    const show = s.on && !s.intro && !s.overview && (s.phase === "room" || s.phase === "flight");
    const goal = show ? view.nextGoal(s.met, s.broken) : null;
    const sign = goal ? goalSign(cam.frame, goal, s.com[0]) : null;
    goalEl.classList.toggle("on", Boolean(sign));
    if (!sign) return;
    const r = canvas.getBoundingClientRect();
    const topPx = r.top + (cam.topM / cam.h) * r.height;
    const playPx = r.bottom - topPx;
    const size = 30;
    const y = topPx + (1 - sign.yFrac) * playPx - 0.5 * size;
    const x = sign.side > 0 ? r.right - size - 10 : r.left + 10;
    goalEl.style.left = `${Math.round(x)}px`;
    goalEl.style.top = `${Math.round(y)}px`;
    goalEl.style.transform = sign.side > 0 ? "" : "scaleX(-1)";
    const col = `#${view.matHex(goal.mat).toString(16).padStart(6, "0")}`;
    goalChev.setAttribute("stroke", col);
    goalRing.setAttribute("stroke", col);
    goalRing.setAttribute("stroke-dasharray", `${(sign.near * RING_LEN).toFixed(1)} ${RING_LEN.toFixed(1)}`);
    s.goalSign = { ...sign, x, y, mat: goal.mat };
  }

  // ---- Wire --------------------------------------------------------------------
  const origHello = connection.onHello;
  connection.onHello = (hello) => {
    origHello?.(hello);
    if (!hello?.range) return;
    s.hello = hello.range;
    view.configure(hello);
    toys.setHello(hello.range.toybox);
    machine.setHello(hello.range.machine);
    s.far = makeFarLayout(hello.range.far);
    flightUi.setFar(s.far);
    s.framesKey = "";
    // The save of this browser, once per page load (a reconnect keeps the server's wallet)
    if (!s.restoreChecked) {
      s.restoreChecked = true;
      const save = readSave();
      if (save) {
        send({
          cmd: "range_restore",
          best: save.best && typeof save.best === "object" ? save.best : {},
          best_goal: save.best_goal && typeof save.best_goal === "object" ? save.best_goal : {},
          ...(save.wallet && typeof save.wallet === "object" ? { wallet: save.wallet } : {}),
          ...(Number.isFinite(Number(save.field_best_m)) ? { field_best_m: Number(save.field_best_m) } : {}),
        });
        s.resumeStage = Boolean(save.wallet && typeof save.wallet === "object");
        if (save.run_meta && typeof save.run_meta === "object") {
          s.runMeta = save.run_meta;
          send({ cmd: "range_run", op: "restore", meta: save.run_meta });
        }
      }
    }
  };

  const origScene = connection.onScene;
  connection.onScene = (msg) => {
    origScene?.(msg);
    if (typeof msg?.settings?.preset === "number") s.preset = msg.settings.preset;
    const r = msg?.range;
    if (!r) {
      if (!card.hidden) renderCard();
      return;
    }
    const prevBest = s.fieldBestM;
    s.runMeta = runMetaMax(s.runMeta, r.runmode?.meta);
    s.runmode = r.runmode || null;
    if (Number.isFinite(Number(r.field_best_m))) s.fieldBestM = Math.max(0, Number(r.field_best_m));
    if (r.wallet) {
      s.wallet = r.wallet;
      const before = s.money;
      s.money = Number(r.wallet.money_cents) || 0;
      if (s.money < before && pillPending) payout.skip(); // a buy while the motes fly
      if (!pillPending) pill.set(s.money);
      writeSave({ wallet: r.wallet.save, best: r.best || {}, best_goal: r.best_goal || {}, field_best_m: s.fieldBestM, run_meta: s.runMeta });
    } else if (s.fieldBestM > prevBest && s.wallet) {
      writeSave({ wallet: s.wallet.save, best: r.best || {}, best_goal: r.best_goal || {}, field_best_m: s.fieldBestM, run_meta: s.runMeta });
    }
    const wasOn = s.on;
    const prevPhase = s.phase;
    s.on = Boolean(r.on);
    s.phase = r.phase || "off";
    s.level = Number.isInteger(r.level) ? r.level : 0;
    s.course = typeof r.course === "string" ? r.course : "";
    s.coursesOpen = Array.isArray(r.courses_open) ? r.courses_open : [];
    s.freeKit = Boolean(r.free_kit);
    s.glide = Number.isFinite(Number(r.glide)) ? Number(r.glide) : 0;
    s.levelsOpen = Number(r.levels_open) || 1;
    s.launcher = r.launcher || "sling";
    s.launchers = Array.isArray(r.launchers) ? r.launchers : ["sling"];
    s.kit = r.kit || s.kit;
    // The meters (server/range_meters.py): the marks of the stage and the newest hit; the run's
    // hardest hit so far (a new run starts it again)
    s.meters = r.meters && typeof r.meters === "object" ? r.meters : null;
    // The wrecking courses (server/wreck.py): the structures, and their fall arcs at the launcher
    s.wreck = r.wreck && r.wreck.on ? r.wreck : null;
    view.wreck.setScene(s.wreck);
    view.wreck.setPlanning(s.phase === "room");
    if (s.phase === "flight" && prevPhase !== "flight") s.runHardest = null;
    if (prevPhase === "flight" && s.phase !== "flight") releaseFlightKeys(); // the server lets go at the run's end
    const mh = s.meters?.hit;
    if (s.phase === "flight" && mh && (!s.runHardest || mh.n === s.runHardest.n || mh.force_n >= s.runHardest.force_n)) s.runHardest = mh;
    s.broken = r.broken || [];
    s.met = r.met || [];
    s.damage = r.damage && typeof r.damage === "object" ? r.damage : {};
    s.runHurt = Boolean(r.run?.hurt);
    s.bestGoal = r.best_goal || {};
    if (!s.ffStarted && !startRoom && (ff.active || ff.graduate)) {
      // A new player (and one who came through the first five) starts on his track, Boop in the sling
      s.ffStarted = true;
      s.resumeStage = false;
      if (!s.on) {
        send({ cmd: "range_level", course: "field" });
        send({ cmd: "range", on: true });
      } else if (s.course !== "field") send({ cmd: "range_level", course: "field" });
    }
    if (s.resumeStage && !s.on && !s.course && s.coursesOpen.includes("field") && Number(s.wallet?.levels?.[0]?.cleared || 0) > 0) {
      // After a reload, a player who has his track opens the Range on it (server/machine.py)
      s.resumeStage = false;
      send({ cmd: "range_level", course: "field" });
    }
    if (s.resumeStage) {
      // After a reload, the Range opens at the newest open stage, not at stage 1 (once, before the
      // player enters; the restore's scene brings the open stages)
      const to = s.on ? -1 : resumeLevel(s.levelsOpen, s.level, s.course);
      if (s.on || to >= 0) s.resumeStage = false;
      if (to >= 0) send({ cmd: "range_level", level: to });
    }
    if (r.surf_part) view.setSurfParts(r.surf_part); // the HELLO came before the server had loaded Boop
    if (Number.isFinite(r.rig_x)) s.rigX = r.rig_x;
    contactGate.setPhase(s.phase, performance.now() / 1000);
    if (audio) {
      // The air and the creak only in flight: no flutter at the launcher or under the card
      const lv = rangeLoopLevels(s.on, s.phase);
      audio.airScale = lv.air;
      audio.stretchScale = lv.stretch;
    }
    const stageKey = s.course ? `c:${s.course}` : `l:${s.level}`;
    const newLevel = s.on && (stageKey !== s.builtKey || !wasOn);
    if (s.on !== wasOn) {
      document.body.classList.toggle("rg-on", s.on);
      if (s.on) roomBuild?.exit?.(); // the Build tray belongs to the room
      if (audio) {
        audio.contactGate = s.on ? (c) => contactGate.admit(c, performance.now() / 1000) : null;
      }
      view.setOn(s.on);
      setOverride(s.on);
      if (!s.on) {
        replay.clear();
        s.intro = null;
        fade.hidden = true;
        s.aim = null;
        s.testAim = null;
        s.pan = null;
        s.panKeys.clear();
        setCursor("");
        drawer.hidden = true;
        // The frame step stops with the Range: its edge tabs and its goal sign must not stay on the room
        tabs.update(null, PAN_TAB.topFrac * pageSize()[1]);
        goalEl.classList.remove("on");
      }
      plan.clear();
    }
    if (newLevel) {
      replay.clear();
      const row = levelRow();
      if (row) {
        view.setLevel(row, s.rigX, rigY());
        view.farField.setLayout(s.course === "field" ? s.far : null, s.rigX, rigY());
        s.builtLevel = s.level;
        s.builtKey = stageKey;
        s.framesKey = "";
        s.ghost = null;
        view.setGhost(null);
        plan.open(); // a stage opens at its start zoom: its first goal or target shows, or its way does (startZoom)
        s.tabPulse = true;
        if (row.endless) {
          s.intro = null;
          fade.hidden = true;
          const f = frames();
          if (f) {
            plan.setStage(f);
            cam.cut(homeNow(f));
          }
        } else {
          startIntro();
        }
      }
    }
    view.setLauncher(s.launcher);
    view.setZone(zoneNow());
    const restKey = `${s.course || s.level}|${s.launcher}`;
    let restChanged = false;
    if (s.on && restKey !== s.restKey) {
      s.restKey = restKey;
      s.restAngle = restAngleFor(s.restAngles, s.course || s.level, s.launcher);
      view.setRestAngle(s.restAngle);
      restChanged = true;
      if (s.ghost && s.ghost.launcher !== s.launcher) {
        s.ghost = null; // the last shot's ghost is the launcher's own (range_gauge.js)
        view.setGhost(null);
      }
    }
    if (s.phase === "room" && prevPhase !== "room") {
      if (replay.active) stopReplay(false);
      // Again, a new stage, or the Range on: a fresh rig and the gear of the kit now. The camera cuts
      // back to the launcher under a short cross-fade (never a scroll back), with Boop in the seat
      const again = !newLevel && (prevPhase === "flight" || prevPhase === "tally");
      if (again && s.overrideOn && !s.intro) {
        capturePicture();
        s.cutFade = { t0: performance.now() };
      }
      plan.clear();
      look.reset();
      farReset();
      s.testAim = null;
      view.seatNow(true);
      view.resetRun();
      view.setGear(gearLevels());
      if (s.ghost) view.setGhost(ghostNow());
      const sa = r.seat_aim || { launcher: s.launcher, angle_deg: s.restAngle, pull: 0 };
      const saAng = Number.isFinite(Number(sa.angle_deg)) ? Number(sa.angle_deg) : s.restAngle;
      const saPull = Number.isFinite(Number(sa.pull)) ? Number(sa.pull) : 0;
      const hasNewer = resetSeatSync(sa.launcher || s.launcher, saAng, saPull);
      if (!hasNewer && !s.aim && saPull <= 0.001 && Math.abs(saAng - s.restAngle) > 0.25) {
        sendAim(s.launcher, s.restAngle, 0, true);
      }
    } else if (s.phase === "room" && restChanged) {
      const sa = r.seat_aim || { launcher: s.launcher, angle_deg: s.restAngle, pull: 0 };
      const saAng = Number.isFinite(Number(sa.angle_deg)) ? Number(sa.angle_deg) : s.restAngle;
      const saPull = Number.isFinite(Number(sa.pull)) ? Number(sa.pull) : 0;
      const hasNewer = resetSeatSync(sa.launcher || s.launcher, saAng, saPull);
      if (!hasNewer && !s.aim && saPull <= 0.001 && Math.abs(saAng - s.restAngle) > 0.25) {
        sendAim(s.launcher, s.restAngle, 0, true);
      }
    }
    if (s.phase === "room") {
      view.setGear(gearLevels());
      view.setLauncherTiers(launcherLevels());
    }
    toys.sync(s.on ? r.toybox : null, s.on ? s.phase : "off");
    machine.sync(s.on && s.course === "field" ? r.machine || null : null, s.on ? s.phase : "off");
    if (r.machine?.world) {
      s.zonesSeen = r.machine.world.seen || [];
      s.smashNow = r.machine.world.smash || null; // the legs that are gone and the set pieces that are down
      view.farField.zones.setWorld(r.machine.world); // the places along his track (range_zones_view.js)
    }
    // The first five: what he has done (his powers, his pieces, his best, the places he reached)
    const firstPlace = s.far?.zones?.nextUnseen?.(0, []) || null;
    if (s.course === "field" && r.machine) {
      ff.sync({
        powers: (r.tpicks?.owned || []).length,
        pieces: (r.machine.pieces || []).map((p) => p.key),
        best: s.fieldBestM,
        seen: s.zonesSeen || [],
        townM: firstPlace ? firstPlace.x0 : 0,
      });
    }
    s.townName = firstPlace?.name || "";
    s.townM = firstPlace ? firstPlace.x0 : 0;
    // Before the pull, the toys in the pack already show on him (the run straps them at the launch)
    const worn = s.on ? { ...(r.toybox?.body || {}) } : null;
    if (worn && s.phase === "room") {
      const pack = r.toybox?.pack || [];
      worn.balloons = pack.includes("balloons") ? "lift" : "";
      worn.rocket = pack.includes("rocket") ? "ready" : "";
      // The booster of the kit on the Far Field: on his back at the launcher (the run straps it)
      if (s.course === "field" && Number(s.kit?.tiers?.booster ?? 0) >= 1) worn.rocket = "ready";
    }
    const tev = bodyToys.setState(worn);
    if (tev.pop) sound.toy("pop");
    if (tev.burn) sound.toy("burn");
    if (s.phase === "flight" && prevPhase !== "flight") {
      s.apex = null;
      // The launch took the held Space key: the spread is on from the start (the server's `hold`)
      if (s.heldLaunch && s.keyHold) s.hold = true;
      s.heldLaunch = false;
      replay.beginRun();
      look.reset();
      view.setGhost(null);
      view.clearLoads();
      s.launchedAt = performance.now();
      const fl = s.fired || { pull: 1, angleDeg: s.restAngle, launcher: s.launcher };
      view.release(fl.angleDeg, fl.pull, fl.launcher);
      flightUi.onFlightStart();
      camTarget.reset(s.com);
      settle.reset();
      track.reset(s.com);
      // His launch speed now: the camera moves with him from the release (a late first tick)
      if (s.fired && s.fired.speed > 0) {
        const a = (fl.angleDeg * Math.PI) / 180;
        track.kick(s.fired.speed * Math.cos(a), s.fired.speed * Math.sin(a));
      }
    }
    if (s.phase !== "flight" && s.hold) s.hold = false;
    if (s.phase !== "flight" && s.tense) {
      s.tense = false; // the server lets go at the run's end
      s.keyTense = false;
    }
    // A barrier breaks once, from the SCENE or the hit event, whichever comes first
    // Not in a replay: the clip sets the barriers then (the live state broke a barrier again, before its hit)
    if (!replay.active) {
      view.setNeeds(s.damage); // a barrier that keeps damage needs less: the bars read it
      for (const it of view.setGoals(stageBest(), s.broken, s.met, s.vel)) sound.breakBarrier(it.mat);
      view.setDamage(s.damage);
    }
    if (s.phase === "tally" && prevPhase === "flight" && replay.recording) {
      replay.freeze();
      view.look?.runEnd?.(); // the look's marks know where the clip ends
    }
    if (s.phase !== "tally") s.tourTrace = null;
    const liveRun = s.sceneSeen; // the first SCENE of a page load brings an old run: no pan for it
    s.sceneSeen = true;
    if (r.last_run && r.last_run.id !== s.lastRunId) {
      // A new run on his track: the pan along his machine, once he is at rest (machine_tour.js)
      const tr = s.course === "field" && liveRun ? r.machine?.trace : null;
      s.tourTrace = tr && tr.sig === r.machine?.sig && Array.isArray(tr.pts) && tr.pts.length > 1 ? tr : null;
      s.lastRunId = r.last_run.id;
      s.lastRun = r.last_run;
      s.lastToys = r.toybox?.pieces ? r.toybox.pieces.map((p) => ({ toy: p.toy, x: p.x })) : null;
      const l = r.last_run.launch || {};
      s.ghost = {
        angleDeg: Number(l.angle_deg) || 30,
        pull: Number(l.pull) || 0,
        speed: Number(l.speed_mps) || 0,
        launcher: r.last_run.launcher || l.launcher || s.launcher,
        result: r.last_run.result,
      };
      if (r.last_run.result === "clear") sound.clear();
      if (liveRun && s.course === "field" && r.last_run.level === "field" && !runUi.active()) {
        // The first five: a launch on his track came to its end (the next thing may come now)
        ff.runEnd({
          pieces: (r.machine?.pieces || []).map((p) => p.key),
          smashed: Number(r.last_run.wreck?.pay) > 0,
          reached: ff.reached || (r.last_run.zones_new || []).length > 0,
        });
      }
      flightUi.onRunEnd(r.last_run.result);
      payRun(r.last_run);
      // The new medals of the run: the Goals control shows a dot, and one short cue sounds
      const got = newMedals(r.last_run.pay);
      if (newCrew(r.last_run.pay).length) got.push({ track: "crew" }); // a new level of the Band Crew: the same cue
      if (got.length && r.last_run.id !== s.medalsFor) {
        s.medalsFor = r.last_run.id;
        goals.update(goalsModel(s.wallet?.goals), got.map((m) => m.track));
        sound.medal(r.last_run.result === "clear" ? 0.4 : 0);
      }
      for (const cb of runEndListeners) {
        try {
          cb(JSON.parse(JSON.stringify(r.last_run)));
        } catch (err) {
          console.warn("range onRunEnd listener failed", err);
        }
      }
    }
    // A run's pick or its end panel takes the card's place (client/src/range_run.js)
    runUi.update(r.runmode, { on: s.on, phase: s.phase, top: s.bandH, line: s.lastRun ? runCardLine(cardNow()) : "" });
    tpUi.update(r.tpicks, {
      on: s.on,
      track: s.on && s.course === "field" && !runUi.active(),
      phase: s.phase,
      top: s.bandH,
      simple: ff.step() < 3, // the first five and the steps after it: short pick cards
      // The first power comes after the glass: a float power lifts him over the glass wall.
      // A first reach of a place: its card shows alone, and the picks come at the sling after Again
      hold: (ff.active && ["pull", "pad", "glass"].includes(ff.stage())) || (s.phase === "tally" && (s.lastRun?.zones_new || []).length > 0),
      noBar: !ff.shows("powers"),
      noSmash: ff.active && ["pull", "pad"].includes(ff.stage()),
    });
    // The tray of the first five: one piece at a time, with a gold ghost where it goes
    const guide = s.on && s.course === "field" ? ff.tray((r.machine?.pieces || []).map((p) => p.key)) : null;
    const townStep = ff.active && ff.stage() === "town";
    if (guide && townStep) {
      // On the way to the town: the next piece that he owns and has not put down pulses, with its
      // ghost where he last came down (a launch with the same machine flies the same way)
      // (only a piece that throws him on where he lands: the others ask for a place of his own choice)
      const t = machine.model().tiles.find((q) => !q.shop && q.left > 0 && ["kicker", "spring", "tramp"].includes(q.key));
      if (t) guide.focus = t.key;
    }
    if (guide?.focus) {
      const hx = hintSpot(guide.focus, r.machine?.trace, s.fieldBestM, townStep);
      const len = Number(r.machine?.length) || 60; // (a ghost stays on his track: it ends here)
      if (hx != null) guide.hint = { key: guide.focus, x: +Math.min(hx, len - 3).toFixed(2) };
    }
    machine.setGuide(guide);
    tpFlags.puffs(r.tpfx);
    const looks = runUi.active() ? runUi.looks() : tpUi.looks();
    runMarks.set(looks);
    setSkinPaint(paintOf(looks));
    if (s.on && s.phase === "tally" && s.lastRun && !runUi.blocksCard() && !tpUi.blocksCard()) showCard(true);
    else showCard(false);
    refreshUi();
  };

  /** The larger of each number of two run metas (nothing earned is lost). */
  function runMetaMax(a, b) {
    if (!b || typeof b !== "object") return a || null;
    if (!a || typeof a !== "object") return { ...b };
    const out = { ...b };
    for (const k of ["runs", "best", "wins", "unlocked"]) out[k] = Math.max(Number(a[k]) || 0, Number(b[k]) || 0);
    return out;
  }

  // The skin paint of a run's powers (Ice Skin: frost, Sticky: glue), on the page only: the server's
  // frost and glue change his contacts, and a power's paint must not (client/src/run_marks.js)
  let skinPaint = { frost: 0, glue: 0 };
  let paintEpoch = -1;
  function paintSkin(clear = false) {
    const v = state.vattr;
    const n = Number(state.nVerts) || 0;
    if (!v || n <= 0) return;
    const f = Math.round(skinPaint.frost * 255);
    const g = Math.round(skinPaint.glue * 255);
    if (!clear && f <= 0 && g <= 0) return;
    const body = state.body;
    const piece = state.piece;
    for (let i = 0; i < n; i++) {
      if ((body && body[i] !== 0) || (piece && piece[i] === 0xffff)) continue;
      v[4 * i] = clear ? f : Math.max(v[4 * i], f);
      v[4 * i + 2] = clear ? g : Math.max(v[4 * i + 2], g);
    }
    state.vattrDirty = true;
  }
  function setSkinPaint(p) {
    if (p.frost === skinPaint.frost && p.glue === skinPaint.glue) return;
    const less = p.frost < skinPaint.frost || p.glue < skinPaint.glue;
    skinPaint = p;
    paintSkin(less);
  }
  const origVattr = state.applyVertexAttr;
  state.applyVertexAttr = (msg) => {
    origVattr.call(state, msg);
    paintSkin();
  };

  // Each snapshot feeds the camera's estimate of Boop's motion as it arrives: a frame of a slow
  // page sees only the last two, and a drawn place that holds for a late tick, then jumps, is no
  // speed (docs/RANGE.md section 8)
  const origApply = state.applySnapshot;
  state.applySnapshot = (snap, recvMs) => {
    origApply.call(state, snap, recvMs);
    const c = state.currSnap;
    if (!s.on || !c || c.frame !== snap.frame) return;
    // (a move of the Far Field's origin is no jump: state.js keeps the last snapshot in the new frame)
    if ((Number(c.flags) & SNAP_FLAG.DISCONTINUITY) !== 0 && !state.prevSnap) track.forget();
    const com = snapCom(c);
    const fo = s.course === "field" ? c.far : null; // his true place: the snapshot's place plus its origin
    if (com) track.snap(Number(c.sim_time), Number(c.server_time), com[0] + (fo ? fo.x0 : 0), com[1] + (fo ? fo.y0 : 0), fo ? 1500 : undefined);
  };

  /** Boop's centre in a snapshot (his own vertices, not the parked ones), as the drawn centre. */
  function snapCom(c) {
    const pos = c.pos;
    const body = state.body;
    const piece = state.piece;
    if (!pos || !body || !piece) return null;
    const n = Math.min(Number(c.n_verts) || 0, Math.floor(pos.length / 3), body.length, piece.length);
    let sx = 0;
    let sy = 0;
    let k = 0;
    for (let i = 0; i < n; i++) {
      if (piece[i] === 0xffff || body[i] !== 0) continue;
      sx += pos[3 * i];
      sy += pos[3 * i + 1];
      k++;
    }
    return k > 0 ? [sx / k, sy / k] : null;
  }

  function dispatchRangeEvent(ev, isReplay = false) {
    view.look?.event(ev); // the look draws the injury from the same events
    const v = Array.isArray(ev.vec) ? ev.vec : [0, 0, 0];
    if (ev.a === EV.START) {
      view.clearLoads();
      if (view.wreck) view.wreck.lastBreak = null; // (a new run: no break yet)
      s.lastHitAt = null;
    } else if (ev.a === EV.HIT) {
      const pid = Math.round(v[0]);
      const met = v[1] > 0.5;
      const it = view.items.get(pid);
      const broke = view.hitGoal(pid, Number(v[2]) || 0, met, s.vel);
      s.lastHitAt = [s.com[0], s.com[1]];
      if (it?.kind === "target") sound.bell(Number(ev.magnitude) || 0.5);
      else if (broke) {
        sound.breakBarrier(it.mat);
        if (isReplay) s.replayBreakSounds = (s.replayBreakSounds || 0) + 1;
      }
    } else if (ev.a === EV.GAVE) {
      const part = Math.round(v[0]);
      if (v[1] > 0.5) {
        view.knockout();
        sound.ko();
      } else {
        view.pop(part);
        sound.pop();
      }
      if (!isReplay) boopCam.moment(v[1] > 0.5 ? 1.2 : 0.8);
      view.setLoad(part, 1);
    } else if (ev.a === EV.LOAD) {
      const part = Math.round(v[0]);
      const share = Number(ev.magnitude) || 0;
      view.setLoad(part, share);
      const now = performance.now() / 1000;
      if (!isReplay && sparks(share, partHasGear(part)) && now - s.lastSpark[part] > 0.15) {
        s.lastSpark[part] = now;
        view.sparkAt(part);
      }
    }
  }

  const origEvent = state.onEvent;
  state.onEvent = (ev, snap) => {
    origEvent?.(ev, snap);
    if (ev.type !== EVENT_TYPE.RANGE || !s.on) return;
    if (replay.recording) replay.pushEvent(ev);
    if (replay.active) return;
    dispatchRangeEvent(ev, false);
  };

  // ---- The pay -----------------------------------------------------------------
  /**
   * A run's pay flows to the pill as motes from the places that earned it: the goal, the place of
   * the hit, the top of the flight and the landing place (range_payout.js). The log gets its lines.
   * `again` plays the motion one more time for a picture: no log line, and the money does not change.
   */
  function payRun(run, again = false) {
    const pay = run?.pay;
    if (!pay || (!again && run.id === s.paidFor)) return;
    s.paidFor = run.id;
    if (!ff.shows("shop")) return; // the first five: the money shows with the Shop
    const cents = Number(pay.total_cents) || 0;
    if (cents <= 0) return;
    payout.skip(); // a payout that still flies lands first
    const first = (pay.lines || []).some((x) => x.kind === "first");
    const plan = payoutPlan(pay.lines, s.usualPay);
    if (!again) {
      const tag = s.course ? levelRow()?.name || "" : `Stage ${Number(run.level_index) + 1}`;
      // The log: the run's own pay, then each new medal (a medal pays one time)
      const medals = newMedals(pay);
      const own = cents - medals.reduce((a, m) => a + m.cents, 0);
      sideLog.add({ cents: own, word: payWord((pay.lines || []).find((x) => x.kind !== "medal")), tag });
      for (const m of medals) sideLog.add({ cents: m.cents, word: payWord({ kind: "medal", text: m.text }) });
      if (!first) s.usualPay = usualPay(s.usualPay, own);
    }
    const dc = drawnCom();
    // A wrecking course pays from the structures: the one he hit, and the end of the chain
    const wp = wreckPlaces(run);
    const points = payoutPoints(
      {
        apex: s.apex ? screenOf(s.apex[0], s.apex[1]) : null,
        hit: wp ? screenOf(wp.hit[0], wp.hit[1]) : s.lastHitAt ? screenOf(s.lastHitAt[0], s.lastHitAt[1]) : null,
        goal: wp ? screenOf(wp.goal[0], wp.goal[1]) : goalPlace(run),
        landing: screenOf(dc[0], dc[1]),
      },
      window.innerWidth,
      window.innerHeight
    );
    // The pill counts up as the motes land (or now, when no mote flies)
    pillPending = true;
    payBig = first;
    pillShown = Math.max(0, s.money - cents);
    pill.set(pillShown);
    if (!payout.start(plan, points)) landCents(cents, true, false);
  }

  /** The page point of the goal that paid: the last goal that he met, or else the goal that he hit hardest. */
  function goalPlace(run) {
    const rows = Array.isArray(run?.goals) ? run.goals : [];
    const share = (g) => (Number(g.force_n) || 0) / Math.max(1, Number(g.need_n) || 0);
    let pick = null;
    for (const g of rows) {
      if (g.met) pick = g;
    }
    if (!pick) {
      for (const g of rows) {
        if (share(g) > 0 && (!pick || share(g) > share(pick))) pick = g;
      }
    }
    const at = pick ? view.byKey.get(pick.key)?.group?.position : null;
    return at ? screenOf(at.x, at.y) : null;
  }

  // ---- The card ----------------------------------------------------------------
  function showCard(on) {
    if (!on) {
      card.hidden = true;
      return;
    }
    if (replay.active) return;
    if (card.hidden || s.cardFor !== s.lastRunId) {
      s.cardFor = s.lastRunId;
      card.dataset.wide = readoutNow().wide ? "1" : "";
      placeCard();
      card.hidden = false;
    }
    renderCard();
  }

  /**
   * The card goes on the side away from Boop and from the place of his last hit (it never covers
   * them), then away from the stage's goal (range_logic.js cardSide).
   */
  function placeCard() {
    const W = window.innerWidth;
    const cw = cardWidth(W);
    const pts = [screenOf(s.com[0], s.com[1])];
    if (s.lastHitAt) pts.push(screenOf(s.lastHitAt[0], s.lastHitAt[1]));
    const goalPts = (view.goalPoints?.() || []).map((q) => screenOf(q[0], q[1]));
    // (his track: always left. The Boop cam's window is at the top right, and the rest view holds him in the middle)
    const left = farOn() || cardSide(W, cw, pts, goalPts) === "left";
    card.style.left = left ? "16px" : "auto";
    card.style.right = left ? "auto" : "16px";
    card.dataset.side = left ? "left" : "right";
  }

  /**
   * The card never covers Boop. It is placed when the run ends, and a knocked-out Boop can still
   * roll back under it (at 1280 wide the card covers the left 28 percent of the page and he comes
   * to rest near 30 percent): then it goes to the other side, when that side is clear. Each frame
   * while it shows.
   */
  function keepCardClear() {
    if (card.hidden || look.active || farOn()) return; // while the player looks away the card holds its side
    const W = window.innerWidth;
    const cw = cardWidth(W);
    const dc = drawnCom();
    const p = screenOf(dc[0], dc[1]);
    const near = (x0) => p.x > x0 - 40 && p.x < x0 + cw + 40;
    const onLeft = card.dataset.side === "left";
    if (!near(onLeft ? 16 : W - 16 - cw) || near(onLeft ? W - 16 - cw : 16)) return;
    card.style.left = onLeft ? "auto" : "16px";
    card.style.right = onLeft ? "16px" : "auto";
    card.dataset.side = onLeft ? "right" : "left";
  }

  /** The card's width: 340 px, or 400 px when the read-out has rows (ui_css.js .rg-card, hurt_readout_view.js). */
  function cardWidth(W) {
    return Math.min(card.dataset.wide === "1" ? 400 : 340, W - 32);
  }

  /** The model of the card's read-out for the last run (hurt_readout.js). */
  function readoutNow() {
    return readoutModel(s.lastRun, levelRow(), s.lastToys);
  }

  function cardNow() {
    const m = cardModelNow();
    // A cleared wrecking course: Space goes on to the next yard
    if (m.tone === "clear" && wreckOffer(m)) {
      m.next = true;
      m.primary = "next";
    }
    return m;
  }

  function cardModelNow() {
    return cardModel({
      run: s.lastRun,
      eco: s.wallet,
      last: s.wallet?.last || null,
      moneyCents: s.money,
      levelIdx: s.level,
      levelsOpen: s.levelsOpen,
      levelCount: levelCount(),
      materialsOpen: Boolean(s.freeKit) || s.level + 1 >= Number(s.hello?.material_from || 5),
      worn: s.kit?.tiers || null,
      isCourse: Boolean(s.course),
      freeKit: Boolean(s.freeKit),
    });
  }

  function renderCard() {
    if (card.hidden) return;
    const m = cardNow();
    card.dataset.tone = m.tone;
    const ro = readoutNow();
    card.dataset.wide = ro.wide ? "1" : "";
    ro.launcherTop = powerNow(); // the card's bars use the band's scale
    readout.render(ro);
    // A long course: its own line. One truth: the run's distance is where he came to rest, and a
    // hurt run sets no best
    let courseLine = null;
    if (s.course) {
      const dist = Math.round(Number(s.lastRun?.measures?.distance_m) || 0);
      const hurt = m.tone === "ko" || m.tone === "pop";
      const best = Math.round(hurt ? s.fieldBestM || 0 : Math.max(dist, s.fieldBestM || 0));
      if (s.lastRun?.result === "field") courseLine = `Flew ${fmtDistance(dist)}! Best: ${fmtDistance(best)}.`;
      else if (s.course === "field" && hurt) courseLine = `${m.line} (${fmtDistance(dist)} · Best ${fmtDistance(best)})`;
      else if (levelRow()?.goal_card) {
        // A training stage or a pose stage: the card says that he learned it. A miss is the plain
        // fact of the run (range_logic.js causeLine): the card gives no advice
        if (m.tone === "clear") courseLine = `Cleared! That is the ${levelRow().name}.`;
      } else if (m.tone === "clear") courseLine = `Cleared! Boop broke the ${levelRow()?.name || "wall"} and stayed whole.`;
    }
    const wl = wreckLine(s.lastRun, m.tone);
    if (wl) courseLine = wl;
    wreckCard.render(s.lastRun, dollars);
    cardPay.hidden = false;
    cardBuys.hidden = false;
    shop.offer.hidden = false;
    // The clear that opens a long course names it (its row is new in the Stages list)
    // The first clear of a course of a chain names the next one (the pop stages)
    const opened =
      m.tone === "clear" && !s.course
        ? (s.wallet?.courses || []).find((c) => c.open && !c.opens_with && Number(s.wallet?.last?.walls_before) + 1 === Number(c.opens_after))
        : m.tone === "clear" && s.course
          ? (s.wallet?.courses || []).find(
              (c) => c.open && c.opens_with === s.course && Number((s.wallet?.courses || []).find((x) => x.key === s.course)?.cleared) === 1,
            )
          : null;
    const news = opened && opened.key !== longOffer(m)?.key ? ` New in Stages: the ${opened.name}.` : "";
    // The first clear of a stage that teaches a pose puts the next pose in the Shop
    const firstClear = m.tone === "clear" && s.course && Number((s.wallet?.courses || []).find((x) => x.key === s.course)?.cleared) === 1;
    const pose = firstClear ? (s.wallet?.kit || []).find((k) => k.kind === "pose" && k.after === s.course && Number(k.level) < 1) : null;
    const poseNews = pose ? ` New in the Shop: the ${pose.name}.` : "";
    // A new place along his track, and what it opened; else the next place out there (range_zones.js)
    // (in the first five the bar names the town ahead: the card names only a place that he reached)
    const placeNews =
      s.lastRun?.level === "field" && !runUi.active() && (ff.shows("all") || (s.lastRun?.zones_new || []).length > 0)
        ? zoneNews(s.far?.zones, s.lastRun?.zones_new, s.zonesSeen, Number(s.lastRun?.measures?.distance_m) || 0, (k) => machine.hello?.pieces?.[k]?.name || "")
        : "";
    // A set piece of a place that came down (range_zones.js smashNews)
    const downNews = s.lastRun?.level === "field" && !runUi.active() ? smashNews(s.lastRun?.smash_down) : "";
    cardLine.textContent = (courseLine ?? m.line) + news + poseNews + placeNews + downNews;
    payAmt.textContent = `+${dollars(m.payCents)}`;
    payWallet.textContent = `wallet ${dollars(s.money)}`;
    renderCardGoals();
    const keys = cardKeys(m.primary, s.lookAway);
    againBtn.textContent = "";
    againBtn.append("Again", el("kbd", "", keys.again));
    againBtn.className = `rg-btn${m.primary === "again" ? " primary" : ""}`;
    const long = wreckOffer(m) || longOffer(m) || (m.next ? null : poseOffer());
    // (his track and a wreck yard: the button names it, and they are not "the first long stage")
    card.dataset.long = long && long.key !== "field" && !long.wreck ? "1" : "";
    nextBtn.hidden = !m.next && !long;
    nextBtn.textContent = "";
    nextBtn.append(long ? long.name : "Next stage", el("kbd", "", keys.next));
    nextBtn.className = `rg-btn${m.primary === "next" ? " primary" : ""}`;
    renderAlso(nextBtn.hidden ? "" : long?.key || "");
    // The first five: the card is one line and Again (the money flies to the pill once the Shop is open)
    const ffCard = ff.calm;
    for (const x of [readout.el, wreckCard.el, cardPay, cardBuys, shop.offer, cardMedals, cardGoal, cardCrew, nextBtn, cardAlso]) x.classList.toggle("ff-off", ffCard);
    if (ffCard) {
      card.dataset.long = "";
      card.dataset.wide = "";
      const smash = Number(s.lastRun?.wreck?.pay) || 0;
      // A first reach of a place: the card names the place and the flight, nothing more (the Shop
      // pulses for the place's new piece, and the fireworks were in the world)
      const reach = (s.lastRun?.zones_new || []).map((id) => s.far?.zones?.byId?.(id)?.name).filter(Boolean);
      const hurt = m.tone === "ko" || m.tone === "pop";
      if (reach.length && !hurt && !runUi.active()) {
        cardLine.textContent = `${reach.join(" and ")}! Flew ${Math.round(Number(s.lastRun?.measures?.distance_m) || 0)} m.` + downNews;
      }
      if (smash > 0 && !hurt) cardLine.textContent += ` Smashed $${Math.round(smash)}!`;
    }
    if (runUi.active()) {
      // In a run the card is the miss and the tries left: no pay, no Shop, no next stage
      const tl = runUi.triesLeft();
      cardLine.textContent = `${runCardLine(m)} ${tl} ${tl === 1 ? "try" : "tries"} left.`;
      for (const x of [cardPay, cardBuys, shop.offer, cardMedals, cardGoal, cardCrew, nextBtn, cardAlso]) x.hidden = true;
      card.dataset.long = "";
      againBtn.textContent = "";
      againBtn.append("Try again", el("kbd", "", cardKeys("again", s.lookAway).again));
      againBtn.className = "rg-btn primary";
    }
  }

  /**
   * The open things that he has not tried yet, after his first clear (his track, the first wreck
   * yard, a run). Each is a small button with its name and a few plain words. ``nextKey``: the course
   * that the card's Next button names already (it is not named twice).
   */
  function alsoOffers(nextKey) {
    const out = [];
    const cleared = (key) => Number((s.wallet?.courses || []).find((c) => c.key === key)?.cleared) > 0;
    if (!(Number(s.wallet?.levels?.[0]?.cleared) > 0) && !ff.graduate) return out;
    if (s.coursesOpen.includes("field") && s.course !== "field" && nextKey !== "field" && !(Number(s.fieldBestM) > 0)) {
      out.push({ key: "field", name: "Your Track", words: "build a machine that throws him far" });
    }
    const yards = wreckCourses();
    const yard = yards.find((c) => s.coursesOpen.includes(c.key));
    if (yard && !yards.some((c) => cleared(c.key)) && s.course !== yard.key && nextKey !== yard.key) {
      out.push({ key: yard.key, name: yard.name, words: "Boop is a wrecking ball: knock it all down" });
    }
    if (!(Number(s.runMeta?.runs) > 0)) out.push({ key: "run", name: "A run", words: "six challenges, pick powers" });
    return out;
  }
  function renderAlso(nextKey) {
    const offers = alsoOffers(nextKey);
    cardAlso.textContent = "";
    cardAlso.hidden = offers.length === 0;
    if (!offers.length) return;
    cardAlso.append(el("span", "rg-also-head", "Also open:"));
    for (const o of offers) {
      const b = btn("", "rg-also", `btn-range-also-${o.key}`);
      b.append(el("b", "", o.name), el("span", "", o.words));
      b.addEventListener("click", () => {
        if (o.key === "run") {
          // The run's panel says what a run is, and Enter starts it
          if (replay.active) stopReplay(false);
          showCard(false);
          send({ cmd: "range_again" });
          if (!runUi.active()) runUi.button.click();
          return;
        }
        if (replay.active) stopReplay(false);
        showCard(false);
        send({ cmd: "range_level", course: o.key });
      });
      cardAlso.append(b);
    }
  }

  /** A run's distance challenge: its goal (m), or 0. The bar shows it in place of his track's best. */
  function runGoalM() {
    return runUi.active() ? Math.max(0, Number(runUi.challenge()?.goal?.distance_m) || 0) : 0;
  }

  /** The card's line in a run: the miss as a fact (a far challenge: how far, and its goal). */
  function runCardLine(m) {
    const ch = runUi.challenge();
    const goalM = Number(ch?.goal?.distance_m) || 0;
    if (goalM > 0 && m.tone !== "ko" && m.tone !== "pop") {
      const dist = Math.round(Number(s.lastRun?.measures?.distance_m) || 0);
      return `Flew ${fmtDistance(dist)}. The goal is ${fmtDistance(goalM)}.`;
    }
    // A wreck yard in a run: what he wrecked and what the yard needs (a yard has no barrier)
    return wreckLine(s.lastRun, m.tone) || m.line;
  }

  /** The card's goal part: the new medals of its run, and one line that names the nearest next medal. */
  function renderCardGoals() {
    const got = newMedals(s.lastRun?.pay);
    const gm = goalsModel(s.wallet?.goals);
    const near = gm.nearest;
    // The Band Crew: its new levels of this run, and the odometer's line after a run on his track
    // when the next level is near (a 40 km goal on each card of a new player is noise)
    const crewUp = newCrew(s.lastRun?.pay);
    const crew = s.lastRun?.level === "field" && !runUi.active() && gm.crew && gm.crew.share >= CREW_NEAR_SHARE ? gm.crew : null;
    const crewLine = crew ? GOALS_UI.crew.card.replace("{odo}", crew.odoText).replace("{line}", crew.line) : "";
    const key = JSON.stringify([s.lastRun?.id, got.map((x) => [x.track, x.tier]), near?.text || "", crewUp.map((x) => x.level), crewLine]);
    if (key === s.cardGoalsKey) return;
    s.cardGoalsKey = key;
    cardMedals.textContent = "";
    const fold = cardMedalsModel(got, crewUp);
    if (fold.fold) {
      // Many new medals at once (the Viaduct's dive gave seven): one compact row of their pictures
      // and their sum, so that the card keeps Again and Next on screen
      const row = el("div", "rg-card-medal fold");
      row.dataset.track = "fold";
      row.dataset.count = String(fold.count);
      const arts = el("span", "arts");
      for (const x of crewUp) {
        const a = el("span", "art");
        a.innerHTML = crewArt(x.level);
        a.title = x.text;
        arts.appendChild(a);
      }
      for (const x of got) {
        const a = el("span", "art");
        a.innerHTML = medalArt(["bronze", "silver", "gold", "platinum"][x.tier - 1] || "bronze", x.track);
        a.title = x.text;
        arts.appendChild(a);
      }
      row.append(arts, el("b", "", `${fold.count} new medals`), el("span", "pay", fold.cents > 0 ? `+${dollars(fold.cents)}` : ""));
      cardMedals.appendChild(row);
    }
    for (const x of fold.fold ? [] : crewUp) {
      const row = el("div", "rg-card-medal crew");
      row.dataset.track = "crew";
      row.dataset.tier = String(x.level);
      const art = el("span", "art");
      art.innerHTML = crewArt(x.level);
      row.append(art, el("b", "", x.text));
      cardMedals.appendChild(row);
    }
    for (const x of fold.fold ? [] : got) {
      const row = el("div", "rg-card-medal");
      row.dataset.track = x.track;
      row.dataset.tier = String(x.tier);
      const art = el("span", "art");
      art.innerHTML = medalArt(["bronze", "silver", "gold", "platinum"][x.tier - 1] || "bronze", x.track);
      row.append(art, el("b", "", x.text), el("span", "pay", `+${dollars(x.cents)}`));
      cardMedals.appendChild(row);
    }
    cardMedals.hidden = got.length + crewUp.length === 0;
    cardGoal.textContent = near ? near.text : "";
    cardGoal.hidden = !near;
    cardCrew.textContent = crewLine;
    cardCrew.hidden = !crewLine;
  }

  function startReplay() {
    if (!s.on || !replay.hasClip()) return false;
    if (replay.active) stopReplay(false);
    const liveSnap = view.snapshotGoals();
    const liveMeta = {
      broken: s.broken.slice(),
      met: s.met.slice(),
      damage: { ...s.damage },
      goalBars: liveSnap.goalBars,
      liveBest: liveSnap.liveBest,
      breaks: view.breaks || 0,
      cardWasOpen: !card.hidden,
    };
    if (!replay.start(performance.now(), cam.frame, liveMeta)) return false;
    s.replayBreakSounds = 0;
    showCard(false);
    view.clearFx();
    view.look?.post?.clear?.();
    view.look?.hurt?.reset?.();
    view.look?.replay?.(true, replay.durationS); // the replay's frame, and the marks go back
    const first = replay.clip[0];
    view.restoreBarriers(first.broken, first.met, first.damage, first.goalBars);
    s.replaySample = null;
    return true;
  }

  function stopReplay(restoreCard = true) {
    if (!replay.active) return;
    const saved = replay.stop();
    s.replaySample = null;
    view.look?.post?.clear?.();
    view.look?.replay?.(false, 0);
    if (saved) {
      if (Number.isFinite(Number(saved.breaks))) view.breaks = Number(saved.breaks);
      view.restoreBarriers(saved.broken, saved.met, saved.damage, saved.goalBars, saved.liveBest);
      if (restoreCard && s.on && s.phase === "tally" && s.lastRun) showCard(true);
    }
  }

  function again() {
    if (replay.active) stopReplay(false);
    view.look?.post?.clear?.();
    showCard(false);
    send({ cmd: "range_again" });
  }
  /**
   * His track (server/machine.py, 2026-12-10): the first stage teaches the pull, and its clear sends
   * him to his own track. The card of a run on a stage that is cleared offers the track too.
   */
  function trackOffer(m) {
    if (s.course || !s.coursesOpen.includes("field")) return null;
    const row = (Array.isArray(s.hello?.courses) ? s.hello.courses : []).find((c) => c.key === "field");
    if (!row) return null;
    const cleared = Number(s.wallet?.levels?.[s.level]?.cleared || 0) > 0;
    return m.tone === "clear" || (cleared && s.level === 0) ? row : null;
  }
  /** After the last stage is cleared the card offers the first long stage (playtest of 2026-12-08). */
  function longOffer(m) {
    const t = trackOffer(m);
    if (t) return t;
    const c = (Array.isArray(s.hello?.courses) ? s.hello.courses : [])[0];
    const open = c && s.coursesOpen.includes(c.key);
    return open && !s.course && !m.next && m.tone === "clear" && s.level + 1 >= levelCount() ? c : null;
  }
  /** A stage of a pose that is open and not cleared (the stage after a pose buy teaches the pose):
   * the card offers it when it has no next stage of the track to offer. */
  function poseOffer() {
    const row = (Array.isArray(s.wallet?.courses) ? s.wallet.courses : []).find(
      (c) => c.needs && c.open && !(Number(c.cleared) > 0) && c.key !== s.course,
    );
    return row ? (Array.isArray(s.hello?.courses) ? s.hello.courses : []).find((c) => c.key === row.key) || null : null;
  }
  /** The wrecking courses (server/wreck_courses.py), in their order. */
  function wreckCourses() {
    return (Array.isArray(s.hello?.courses) ? s.hello.courses : []).filter((c) => c.wreck);
  }
  /** On a wrecking course the card offers the next one that is open (after a clear, or when it is open). */
  function wreckOffer(m) {
    const list = wreckCourses();
    const i = list.findIndex((c) => c.key === s.course);
    if (i < 0) return null;
    const nx = list[i + 1];
    return nx && s.coursesOpen.includes(nx.key) && (m.tone === "clear" || Number((s.wallet?.courses || []).find((x) => x.key === nx.key)?.cleared) > 0) ? nx : null;
  }
  function next() {
    if (runUi.active()) return again(); // a run has no next stage: the run picks it
    const m = cardNow();
    const long = wreckOffer(m) || longOffer(m) || (m.next ? null : poseOffer());
    showCard(false);
    send(long ? { cmd: "range_level", course: long.key } : { cmd: "range_again", next: true });
  }
  function primary() {
    const m = cardNow();
    if (m.primary === "next" && m.next) next();
    else again();
  }
  againBtn.addEventListener("click", again);
  nextBtn.addEventListener("click", next);

  // ---- Strip, drawer -----------------------------------------------------------------
  function refreshUi() {
    enterBtn.hidden = s.on || !s.hello;
    strip.hidden = !s.on;
    band.hidden = !s.on;
    // The Field's control comes with the clear that opens it (a locked control would only confuse).
    // The look shows it in the Stages list (range_look/ui_css.js: the bar does not name a course twice)
    fieldBtn.hidden = !s.coursesOpen.includes("field");
    fieldBtn.classList.toggle("on", s.course === "field");
    const row = levelRow();
    if (row) {
      if (s.course) {
        stageBox.hidden = s.course === "field";
        stageName.textContent = row.name;
        // A stage past the track says its goal too (the Greenhouse: a toy from below, not a pull alone)
        stageGoal.textContent = row.goal_text || "";
        stageGoal.hidden = !row.goal_text;
      } else {
        stageBox.hidden = false;
        stageGoal.hidden = false;
        stageName.textContent = `Stage ${s.level + 1} of ${levelCount()} · ${row.name}`;
        stageGoal.textContent = row.goal_text || "";
      }
    }
    const pickFrom = Number(s.hello?.launcher_pick_from || 3);
    const matFrom = Number(s.hello?.material_from || 5);
    launcherGroup.hidden = s.freeKit ? s.phase !== "room" : !(s.level + 1 >= pickFrom && s.launchers.length > 1);
    slingBtn.classList.toggle("on", s.launcher === "sling");
    cannonBtn.classList.toggle("on", s.launcher === "cannon");
    cannonBtn.disabled = !s.launchers.includes("cannon");
    matGroup.hidden = s.freeKit ? s.phase !== "room" : !(s.level + 1 >= matFrom);
    matBtns.forEach((b, i) => b.classList.toggle("on", s.preset === i));
    stagesBtn.hidden = s.levelsOpen <= 1 && s.coursesOpen.length === 0;
    shop.button.hidden = !(s.on && (s.phase === "room" || s.phase === "tally"));
    if (shop.button.hidden && shop.isOpen) shop.close();
    goals.button.hidden = shop.button.hidden;
    if (goals.button.hidden && goals.isOpen) goals.close();
    if (s.wallet) {
      goals.update(goalsModel(s.wallet.goals));
      shop.update(
        shopModel({
          wallet: s.wallet,
          launcher: s.launcher,
          levelIdx: s.level,
          phase: s.phase,
          moneyCents: s.money,
          freeKit: s.freeKit,
          kit: s.kit,
          glide: s.glide,
        })
      );
    }
    flightUi.syncState({
      freeKit: s.freeKit,
      phase: s.phase,
      launcher: s.launcher,
      kit: s.kit,
      glide: s.glide,
      courseRow: s.course ? row : null,
      stageRow: stageMapRow(),
      bestM: s.fieldBestM,
      goalM: runGoalM(),
      ...barTruth(),
    });
    if (runUi.active()) {
      // A run: the run picks the stage, the kit and the body. The bar names the challenge
      stagesBtn.hidden = true;
      fieldBtn.hidden = true;
      shop.button.hidden = true;
      goals.button.hidden = true;
      if (shop.isOpen) shop.close();
      if (goals.isOpen) goals.close();
      drawer.hidden = true;
      matGroup.hidden = true;
      launcherGroup.hidden = !(s.phase === "room" && s.launchers.length > 1);
      const ch = runUi.challenge();
      if (ch) {
        stageBox.hidden = false;
        stageName.textContent = `${runUi.index() + 1} of ${runUi.count()} · ${ch.name || row?.name || ""}`;
        stageGoal.textContent = ch.goal_text || row?.goal_text || "";
        stageGoal.hidden = !stageGoal.textContent;
      }
    }
    if (ff.step() < 3) {
      // The first five and the steps after it: the bar shows only what he can act on now
      enterBtn.hidden = true;
      runUi.button.hidden = true;
      stagesBtn.hidden = true;
      launcherGroup.hidden = true;
      matGroup.hidden = true;
      drawer.hidden = true;
      fieldBtn.hidden = true; // (he is on his track: the way to it comes with the stages)
      flightUi.mapWrap.hidden = true; // (the bar has no room for the map before the last step)
      if (!ff.shows("room")) {
        backBtn.hidden = true;
        goals.button.hidden = true;
        if (goals.isOpen) goals.close();
      }
      if (!ff.shows("shop")) {
        shop.button.hidden = true;
        if (shop.isOpen) shop.close();
      }
    }
    if (ff.shows("room")) backBtn.hidden = false; // (no other rule hides the way back to the room)
    pill.el.hidden = s.freeKit || !ff.shows("shop");
    sideLog.show(s.on && !s.freeKit && !ff.calm);
    if (s.phase !== "flight") s.ffMeters = !ff.calm; // (the band's height changes only off the flight)
    meters.el.classList.toggle("ff-off", !s.ffMeters);
    // (after the opening by the count of launches the bar names the town until he gets there)
    const townOn = s.on && s.course === "field" && (ff.shows("town") || (ff.shows("next") && !ff.reached)) && s.townM > 0 && !runUi.active();
    // After the opening: the town's set piece is the next thing to bring down (until it is down)
    const nextSet = !townOn && s.on && s.course === "field" && ff.shows("next") && !runUi.active() ? townSet() : null;
    town.el.hidden = !townOn && !nextSet;
    if (townOn) town.set(s.townName, s.townM, s.fieldBestM);
    else if (nextSet) town.next(nextSet.name, nextSet.m, nextSet.legs);
    // A control that came now pulses until it is used
    // On the way to the town with every piece down and money to spend: the Shop pulses (once a launch)
    const shopCall = ff.active && ff.stage() === "town" && !machine.guide?.focus && s.money >= 1200 && s.shopSeenRun !== ff.v.runs;
    for (const [b, k] of [[shop.button, "shop"], [backBtn, "room"], [runUi.button, "run"], [stagesBtn, "stages"], [goals.button, "goals"]]) {
      b.classList.toggle("ff-pulse", (ff.fresh.has(k) || (k === "shop" && shopCall)) && !b.hidden);
    }
    lookUi.sync({ allClear: Number(s.wallet?.levels?.[levelCount() - 1]?.cleared || 0) > 0, course: s.course });
    layout();
  }

  /** A short stage's row when its start view hides its first goal (START.capZoom): the top bar's map shows the way. */
  function stageMapRow() {
    if (s.course || !s.on) return null;
    const f = frames();
    return f?.goalHidden ? levelRow() : null;
  }

  /** The Field's bar: the run's own distance after the run, and whether this run is hurt (no best). */
  function barTruth() {
    const ended = s.phase === "tally" && s.lastRun;
    const res = ended ? s.lastRun.result : "";
    return {
      lastDistM: ended ? Number(s.lastRun?.measures?.distance_m) : NaN,
      hurt: ended ? res === "ko" || res === "pop" : s.runHurt,
    };
  }

  function renderDrawer() {
    drawer.textContent = "";
    const eco = s.wallet?.levels || [];
    // The wrecking courses first: the yards to wreck (server/wreck_courses.py)
    const wrecks = wreckCourses().filter((c) => s.coursesOpen.includes(c.key));
    for (const c of wrecks) {
      const on = s.course === c.key;
      const done = Number((s.wallet?.courses || []).find((x) => x.key === c.key)?.cleared) > 0;
      const b = btn(`${c.name}${done ? " \u2713" : ""}`, `rg-btn wreck${on ? " on" : ""}`, `btn-range-course-${c.key}`);
      b.addEventListener("click", () => {
        drawer.hidden = true;
        if (s.course !== c.key) send({ cmd: "range_level", course: c.key });
      });
      drawer.appendChild(b);
    }
    if (wrecks.length) drawer.appendChild(el("div", "rg-drawer-sep"));
    for (let i = 0; i < Math.min(levelCount(), s.levelsOpen); i++) {
      const row = levelRow(i, "");
      const done = Number(eco[i]?.cleared || 0) > 0;
      const on = !s.course && i === s.level;
      const b = btn(`${i + 1}. ${row?.name || ""}${done ? " ✓" : ""}`, `rg-btn${on ? " on" : ""}`, `btn-range-stage-${i + 1}`);
      b.addEventListener("click", () => {
        drawer.hidden = true;
        if (s.course || i !== s.level) send({ cmd: "range_level", level: i });
      });
      drawer.appendChild(b);
    }
    // (his track has its own gold control in the bar: the list has the stages and the long courses)
    const courses = (Array.isArray(s.hello?.courses) ? s.hello.courses : []).filter((c) => c.key !== "field" && !c.wreck && s.coursesOpen.includes(c.key));
    if (courses.length) {
      drawer.appendChild(el("div", "rg-drawer-sep"));
      for (const c of courses) {
        const on = s.course === c.key;
        const b = btn(c.name, `rg-btn${on ? " on" : ""}`, `btn-range-course-${c.key}`);
        b.addEventListener("click", () => {
          drawer.hidden = true;
          if (s.course !== c.key) send({ cmd: "range_level", course: c.key });
        });
        drawer.appendChild(b);
      }
    }
    // The medals: the top medal of each goal ladder. A press opens the Goals page
    drawer.appendChild(el("div", "rg-drawer-sep"));
    drawer.appendChild(goals.strip);
  }

  for (const [b, k] of [[shop.button, "shop"], [backBtn, "room"], [runUi.button, "run"], [stagesBtn, "stages"], [goals.button, "goals"]]) {
    b.addEventListener("click", () => {
      ff.used(k);
      if (k === "shop") s.shopSeenRun = ff.v.runs;
      b.classList.remove("ff-pulse");
    });
  }
  enterBtn.addEventListener("click", () => send({ cmd: "range", on: true }));
  backBtn.addEventListener("click", () => send({ cmd: "range", on: false }));
  stagesBtn.addEventListener("click", () => {
    if (shop.isOpen) shop.close();
    if (goals.isOpen) goals.close();
    drawer.hidden = !drawer.hidden;
    if (!drawer.hidden) renderDrawer();
  });
  fieldBtn.addEventListener("click", () => {
    if (shop.isOpen) shop.close();
    if (goals.isOpen) goals.close();
    drawer.hidden = true;
    if (s.course !== "field") send({ cmd: "range_level", course: "field" });
  });
  function pickLauncher(name) {
    if (!s.launchers.includes(name) || launcherGroup.hidden || s.phase !== "room") return;
    send({ cmd: "range_level", launcher: name });
  }
  slingBtn.addEventListener("click", () => pickLauncher("sling"));
  cannonBtn.addEventListener("click", () => pickLauncher("cannon"));

  // ---- Input -------------------------------------------------------------------
  function setHold(on) {
    if (on === s.hold) return;
    s.hold = on;
    send({ cmd: "range_hold", on });
  }

  /** The tip of the steered flight: the net of the Up and Down keys (server/range_pilot.py). */
  function sendPitch() {
    let v = 0;
    for (const k of s.pitchKeys) v += PITCH_KEYS[k] || 0;
    if (v === s.pitchV) return;
    s.pitchV = v;
    send({ cmd: "range_pitch", v });
  }

  /** The rocket on his back burns while a burn key is down (the fuel ends it). */
  function setBurn(on) {
    if (on === s.burn) return;
    s.burn = on;
    send({ cmd: "range_burn", on });
  }

  /** All the keys of the flight let go: the tip, the burn and the spread of a tip key. */
  function releaseFlightKeys() {
    s.pitchKeys.clear();
    sendPitch();
    s.burnKeys.clear();
    setBurn(false);
    if (s.arrowHold) {
      s.arrowHold = false;
      if (!s.keyHold) setHold(false);
    }
  }

  /** The ball on the Far Field (the A key, held; the server's TENSE): he pops off each ground. The server lets go at the run's end. */
  function setTense(on) {
    if (on === s.tense) return;
    s.tense = on;
    send({ cmd: "range_tense", on });
  }

  /**
   * An act of his body on a stage (server/range_acts.py): the A key makes him a ball that pops off
   * each surface, the S key braces him (he smashes and does not come back). The key holds the act.
   */
  function setAct(name, on) {
    if (s.acts[name] === on) return;
    s.acts[name] = on;
    send({ cmd: "range_act", act: name, on });
  }

  /** The course is the Far Field (docs/RANGE.md "The Far Field"). */
  function farOn() {
    return Boolean(s.on && s.far && s.course === "field");
  }

  /** A new try on the Far Field: the view, his stretch and the catchers start again. */
  function farReset() {
    farCam.reset();
    stretch.reset();
    puff.reset();
    scene.bodyTense = 0;
    scene.noMeshHold = false;
    view.farField.resetRun();
    s.farBody = null;
    s.farBig = 1;
    s.farCut = 0;
    s.farRail = 0;
    s.farDir = [1, 0];
    s.farPrev = { touch: false, water: false, catch: false, rail: false, vy: 0 };
    s.railLine = null;
  }

  /**
   * The Far Field's state of the drawn snapshot, each frame: the solver's frame in the world, the
   * drawn stretch of his body, and the marks and short sounds of a touchdown, a catch and the rail.
   */
  function stepFar(dt) {
    const fa = farOn() ? state.currSnap?.far || null : null;
    s.farAt = fa;
    if (fa) s.far?.setCrew?.(fa.crew); // the Band Crew's level: which laps have stretch catchers
    // TENSE on his face (scene.js: eyes shut tight, puffed cheeks), from the server's own value
    // (a brace on a stage has the same look: scene.actBrace, from the server's level, act_fx.js)
    scene.bodyTense = fa && s.phase === "flight" ? Number(fa.tense) || 0 : 0;
    scene.noMeshHold = Boolean(fa && s.phase === "flight"); // his mesh has no impact hold in a moving frame
    if (!fa || s.phase === "room" || s.phase === "off") {
      s.farBody = null;
      return;
    }
    const P = s.farPrev;
    const touch = (fa.flags & FAR_FLAG.TOUCH) !== 0;
    const water = (fa.flags & FAR_FLAG.WATER) !== 0;
    const caught = fa.catch >= 0;
    const onRail = fa.rail >= 0;
    const sp = Math.hypot(s.vel[0], s.vel[1]);
    if (s.phase === "flight") {
      const fall = Math.max(0, -P.vy);
      const strength = Math.min(1, fall / 25 + sp / 160);
      if (water && !P.water) {
        // The pond takes him: a tall splash and a low plop
        view.farField.touchdown(s.com[0], rigY() + s.far.pondSink, "pond", Math.max(0.5, strength), true);
        sound.far("swallow", strength);
      } else if (touch && !P.touch && !water && fall > 1.5) {
        stretch.land(fall); // a squash, then the wobble rings on
        view.farField.touchdown(s.com[0], rigY() + (fa.band === "pond" ? s.far.pondSink : 0), fa.band, strength, false);
        sound.far(fa.band === "pond" ? "skip" : s.tense || fa.band === "meadow" ? "bounce" : "slide", strength);
      }
      if (caught && !P.catch) {
        view.farField.catchStart(fa.catchLap, fa.catchIdx);
        sound.far("catch", 0.7);
      } else if (!caught && P.catch) sound.far("fling", 1);
      if (onRail && !P.rail) {
        // The rail as he rides it: from his place now, back along the launch's line
        const deg = Number(s.fired?.angleDeg ?? s.restAngle) || 30;
        const a = (deg * Math.PI) / 180;
        const back = Math.max(0, fa.rail) * (s.far.railLen[Math.round(Number(s.kit?.tiers?.rail) || 0)] || 0);
        s.railLine = { x: s.com[0] - Math.cos(a) * back, y: s.com[1] - Math.sin(a) * back, deg, x0: s.com[0], y0: s.com[1] };
        sound.far("rail", 1);
      } else if (onRail && s.railLine) {
        // The rail is his real path: its line goes through where he came on and where he is now
        const R = s.railLine;
        const dx = s.com[0] - R.x0;
        const dy = s.com[1] - R.y0;
        if (Math.hypot(dx, dy) > 6) {
          const a = Math.atan2(dy, dx);
          const back = Math.max(0, fa.rail) * (s.far.railLen[Math.round(Number(s.kit?.tiers?.rail) || 0)] || 0);
          R.deg = (a * 180) / Math.PI;
          R.x = s.com[0] - Math.cos(a) * back;
          R.y = s.com[1] - Math.sin(a) * back;
        }
      }
    }
    P.touch = touch;
    P.water = water;
    P.catch = caught;
    P.rail = onRail;
    if (!touch) P.vy = s.vel[1];
    // The line of his stretch: his path, or the band's pull in a catch. It turns smoothly
    let dx = 0;
    let dy = 0;
    if (caught) {
      const c = s.far.catcher(fa.catchLap, fa.catchIdx);
      if (c) {
        dx = s.com[0] - (s.rigX + c.x);
        dy = s.com[1] - (rigY() + c.y);
      }
    } else if (sp > 4) {
      dx = s.vel[0];
      dy = s.vel[1];
    }
    const n = Math.hypot(dx, dy);
    if (n > 1e-3) {
      const D = s.farDir;
      const sign = dx * D[0] + dy * D[1] < 0 ? -1 : 1; // a line has no front: no half turn
      const k = 1 - Math.exp(-dt / 0.08);
      D[0] += ((sign * dx) / n - D[0]) * k;
      D[1] += ((sign * dy) / n - D[1]) * k;
      const m = Math.hypot(D[0], D[1]) || 1;
      D[0] /= m;
      D[1] /= m;
    }
    // A lost limb, its strands and the stump are drawn with the body's own matrix (range_view.js):
    // his stretch and his size stay when a limb tears, so the failure shows at the size of his body
    const sNow = stretch.step(fa.stretch, dt);
    // His drawn size in flight (HERO): he keeps his size on the page while the frame grows. It
    // follows the frame smoothly. TENSE puffs him up on a spring (PUFF)
    const big = !farCam.on ? 1 : heroSize(farCam.k, plan.homeW || 10);
    s.farBig += (big - s.farBig) * (1 - Math.exp(-dt / HERO.tauS));
    if (Math.abs(s.farBig - 1) < 0.002 && big === 1) s.farBig = 1;
    const g = s.farBig * puff.step(s.phase === "flight" ? fa.tense : 0, dt);
    // The ground under him (a hill is higher than the floor): a grown Boop stands on it
    const floorY = rigY() + (s.far.groundUp ? s.far.groundUp(s.com[0] - s.rigX) : 0);
    // On a rail his picture is at his true place (on the rail's line): the point of the growth is his centre
    s.farRail += ((onRail ? 1 : 0) - s.farRail) * (1 - Math.exp(-dt / HERO.railTauS));
    let lift = heroLift(s.com[1] - floorY) * (1 - s.farRail);
    // On a part of his machine (a belt, a seesaw's cup) the grown Boop stands on his own bottom, not on the ground
    const rb = g > 1.002 && s.course === "field" ? machineView.supportUnder(s.com[0], s.com[1], state.interpPos, state.nVerts) : null;
    const cut = Math.max(0, rb == null ? 0 : lift - rb);
    s.farCut += (cut - s.farCut) * (1 - Math.exp(-dt / (cut > s.farCut ? 0.12 : 0.4))); // (it lets go slowly: no hop)
    lift = Math.max(0, lift - s.farCut);
    s.farBody =
      fa.x0 || fa.y0 || Math.abs(sNow - 1) > 0.002 || Math.abs(g - 1) > 0.002
        ? { ox: fa.x0, oy: fa.y0, s: sNow, dx: s.farDir[0], dy: s.farDir[1], g, lift, floorY: floorY - fa.y0 }
        : null;
  }

  /** What the Far Field's view shows this frame (range_far_view.js update). */
  function farViewState(com, farAt, inFlight) {
    const tier = Math.round(Number(s.kit?.tiers?.rail) || 0);
    let line = s.phase === "room" ? null : s.railLine;
    if (!line && tier > 0) {
      const deg = Number((s.aim || s.testAim)?.angleDeg ?? (s.phase === "room" ? s.restAngle : s.fired?.angleDeg ?? s.restAngle)) || 30;
      const [lx, ly] = view._launchWorld();
      const seat = view.seatAt(deg, 0);
      line = { x: lx + seat.x, y: ly + seat.y, deg };
    }
    return {
      on: farOn() && !s.intro,
      frame: cam.frame,
      com,
      far: farAt,
      railTier: tier,
      aimDeg: line ? line.deg : 30,
      mouth: line ? [line.x, line.y] : null,
      inFlight,
    };
  }

  function screenOf(x, y) {
    return scene.projectToScreen(x, y, 0);
  }

  /** Boop's centre as drawn (the seat moves his picture, not his body). */
  function drawnCom() {
    // (on the Far Field the body's matrix is the solver's frame and his stretch about his centre)
    if (s.farBody) return [s.com[0], s.com[1] + (s.farBody.g - 1) * s.farBody.lift, s.com[2] || 0];
    return view.bodyM ? applyMatrix(view.bodyM, s.com) : s.com.slice();
  }

  /**
   * The meters in the band (range_meters.js): the launch's speed while he aims, his speed in flight,
   * the run's top speed and hardest hit after it. Hidden in a replay and while the shop is open.
   */
  function updateMeters(nowMs) {
    if (!s.meters || replay.active || shop.isOpen) return meters.update(null);
    const tally = s.phase === "tally" && s.lastRun;
    const a = s.phase === "room" ? s.aim || s.testAim : null;
    meters.update(
      {
        phase: s.phase,
        aiming: Boolean(a),
        speed: s.phase === "flight" ? Math.hypot(s.vel[0], s.vel[1]) : a ? Number(a.pull) * powerNow() : 0,
        launcherTop: powerNow(),
        marks: tally && s.lastRun.meters?.marks ? s.lastRun.meters.marks : s.meters.marks,
        // The marks of the pose that he holds now; after the run, of the pose of the hit that decided it
        pose: tally ? s.lastRun.meters?.hit?.pose || "" : heldPose(),
        hit: s.meters.hit,
        runHit: tally ? s.lastRun.meters?.hit || null : s.runHardest || null,
        top: tally ? Number(s.lastRun.meters?.top_speed_mps) || 0 : 0,
        whole: Boolean(tally) && s.lastRun.result !== "ko" && s.lastRun.result !== "pop",
      },
      nowMs,
    );
  }

  /**
   * The pose that the player holds now, by the meters' names (server/range_meters.py POSES): its
   * key is down in the pull (it goes with the launch) or in flight. One pose at a time, as the
   * server's (server/range_world.py _meter_pose): the spread, then the brace, then the ball; the
   * balloon (D) in flight. "" for none. The meters show the marks of that pose.
   */
  function heldPose() {
    const live = s.phase === "flight" || (s.phase === "room" && Boolean(s.aim));
    if (!live) return "";
    if (s.hold || s.keyHold) return "spread";
    if (!farOn() && s.acts.brace) return "brace";
    if (!farOn() && s.acts.curl) return "ball";
    if (s.phase === "flight" && s.airKey) return "air";
    return "";
  }

  /** The launcher's top speed now (m/s): SCENE.range.kit.power_mps. */
  function powerNow() {
    return Number(s.kit?.power_mps?.[s.launcher]) || 18;
  }

  /**
   * The hurt zone of the launcher now (SCENE.range.kit.launch_zone, server/range_launch.py), or null:
   * the part of the pull where the launch itself hurts him with the gear that he wears.
   */
  /** The first place's set piece while it stands: {name, m, legs: the legs still to break}, else null. */
  function townSet() {
    const sets = s.far?.zones?.smash?.sets || [];
    const first = s.far?.zones?.zones?.[0];
    const row = sets.find((q) => q.zone === (first?.id || "town"));
    if (!row || (s.smashNow?.down || []).includes(row.sid)) return null;
    const gone = (s.smashNow?.gone?.[row.sid] || []).length;
    return { name: row.name, m: Number(row.x0) || 0, legs: Math.max(1, (Number(row.need) || 1) - gone) };
  }

  function zoneNow() {
    return s.kit?.launch_zone?.[s.launcher] || null;
  }

  /**
   * The last shot on the scale of the launcher now (range_gauge.js ghostPull): after the buy of a
   * stronger launcher the mark stands at the pull that gives the same launch speed.
   */
  function ghostNow() {
    return s.ghost ? { ...s.ghost, pull: ghostPull(s.ghost, powerNow()) } : null;
  }

  /** The view's width over the play view's (1 or more): the arrow and the mark keep their size on the page. */
  function zoomNow() {
    const f = frames();
    return f ? Math.max(1, cam.w / f.launcher.w) : 1;
  }

  /** The live aim for the view: the pull, the angle, the drag's side, the launch speed and the zoom. */
  function aimForView(a) {
    return { pull: a.pull, angleDeg: a.angleDeg, back: a.back, ok: a.ok, speed: a.pull * powerNow(), scale: zoomNow() };
  }

  /** The page's size in CSS px. */
  function pageSize() {
    return [Math.max(1, canvas.clientWidth || window.innerWidth), Math.max(1, canvas.clientHeight || window.innerHeight)];
  }

  /** The drag of a full pull in CSS px (dragFullPx): page pixels, the same at every zoom. */
  function fullDragPx() {
    const [pw, ph] = pageSize();
    return dragFullPx(pw, ph, view.drawM(s.launcher) * (pw / Math.max(1e-6, cam.w)));
  }

  /** Seed the snapshot-to-pouch aim ring buffer when entering room phase or switching launcher. */
  function resetSeatSync(launcher, angleDeg, pull = 0) {
    const curSeq = (state.currSnap?.last_input_seq ?? 0) >>> 0;
    const keep = (s.aimHistory || []).filter((e) => e.seq > curSeq);
    s.aimHistory = [{ seq: 0, launcher, angleDeg, pull }, ...keep];
    if (!keep.length) {
      s.aimQueued = null;
      s.aimLastSentKey = `${launcher}|${angleDeg.toFixed(2)}|${pull.toFixed(4)}`;
      view.setSeatSync({ launcher, angleDeg, pull });
    }
    return keep.length > 0;
  }

  /** Coalesced range_aim sender (max 1 in-flight, latest pointer always delivered, zero backlog in Pyodide). */
  function sendAim(launcher, angleDeg, pull, force = false) {
    if (!s.on || s.phase !== "room") return;
    const p = Math.max(0, Math.min(1, Number(pull) || 0));
    const ang = Number(angleDeg) || 0;
    const key = `${launcher}|${ang.toFixed(2)}|${p.toFixed(4)}`;
    if (!force && key === s.aimLastSentKey) return;
    if (s.aimSending) {
      s.aimQueued = { launcher, angleDeg: ang, pull: p };
      return;
    }
    s.aimSending = true;
    s.aimLastSentKey = key;
    s.aimQueued = null;
    const prom = connection.sendCommand({ cmd: "range_aim", launcher, angle_deg: ang, pull: p });
    const seq = connection.seq >>> 0;
    s.aimHistory.push({ seq, launcher, angleDeg: ang, pull: p });
    if (s.aimHistory.length > 64) s.aimHistory.shift();
    prom
      .catch(() => {})
      .finally(() => {
        s.aimSending = false;
        if (s.aimQueued && s.on && s.phase === "room") {
          const q = s.aimQueued;
          s.aimQueued = null;
          sendAim(q.launcher, q.angleDeg, q.pull, false);
        }
      });
  }

  /** Look up the aim state reflected in a snapshot stamped with ``lastSeq``. */
  function aimAtSeq(lastSeq) {
    const H = s.aimHistory;
    if (!H.length) return { launcher: s.launcher, angleDeg: s.aim?.angleDeg ?? s.restAngle, pull: s.aim?.pull ?? 0 };
    let best = H[0];
    for (let i = 1; i < H.length; i++) {
      if (H[i].seq <= lastSeq) best = H[i];
      else break;
    }
    return best;
  }

  /** Compute the exact pouch/plate aim matching state.interpPos this frame (using state.js alpha). */
  function seatSyncNow(nowMs) {
    const curr = state.currSnap;
    if (!curr || !s.aimHistory.length) {
      return { launcher: s.launcher, angleDeg: s.aim?.angleDeg ?? s.restAngle, pull: s.aim?.pull ?? 0 };
    }
    const prev = state.prevSnap;
    let alpha = 1.0;
    if (prev && prev.n_verts === curr.n_verts && !curr.impactSnap) {
      const spanMs = Math.max(4, (curr.server_time - prev.server_time) * 1000);
      const elapsed = Math.max(0, nowMs - curr.recvMs);
      alpha = Math.min(1.0, Math.max(0.05, elapsed / spanMs));
    }
    const a1 = aimAtSeq(curr.last_input_seq ?? 0);
    if (alpha >= 0.999 || !prev) return a1;
    const a0 = aimAtSeq(prev.last_input_seq ?? 0);
    if (a0.launcher !== a1.launcher) return a1;
    return {
      launcher: a1.launcher,
      angleDeg: a0.angleDeg + (a1.angleDeg - a0.angleDeg) * alpha,
      pull: a0.pull + (a1.pull - a0.pull) * alpha,
    };
  }

  /** The launcher's own aim range (deg): the sling lobs from 0 to 85, the cannon fires from -30 to 45. */
  function aimRange() {
    return s.hello?.angle_deg_by_launcher?.[s.launcher] || s.hello?.angle_deg || [-30, 85];
  }

  function aimUpdate(ev) {
    const f = frames();
    if (!f || !s.aim) return;
    // The drag in CSS px (y up): a full pull is the same drag on the page at every zoom
    const dx = ev.clientX - s.aim.x0;
    const dy = -(ev.clientY - s.aim.y0);
    const a = aimFromDrag(dx, dy, fullDragPx(), aimRange(), Number(s.hello?.pull_min) || 0.08);
    // The first five: the pull stops short of the pull that hurts him at the launch (first_five.js)
    // (and after it the cap grows with each launch to none)
    if (s.course === "field" && !runUi.active()) a.pull = Math.min(a.pull, ff.cap(zoneNow()));
    s.aim.pull = a.pull;
    s.aim.angleDeg = a.angleDeg;
    s.aim.ok = a.ok;
    s.aim.back = a.back;
    view.setAim(aimForView(a));
    sendAim(s.launcher, a.angleDeg, a.pull);
  }

  function cancelAim(resetServer = true) {
    s.testAim = null;
    if (!s.aim) return;
    const id = s.aim.id;
    s.aim = null; // first: the capture's loss is no lost aim (lostpointercapture)
    try {
      canvas.releasePointerCapture?.(id);
    } catch {
      // not captured
    }
    view.setAim(null);
    if (resetServer && s.phase === "room") sendAim(s.launcher, s.restAngle, 0, true);
  }

  function fire(pull, angleDeg, hold = false) {
    s.testAim = null;
    // A launch before the view is back (a quick drag from a planning view): the camera cuts to the
    // play view under the short cross-fade, as Again does (never a fast scroll back)
    // The zoom stays at the width shown now (a zoom on its way stops: no jump of the scale)
    const f = frames();
    plan.hold();
    if (f && plan.away) {
      if (s.overrideOn) {
        capturePicture();
        s.cutFade = { t0: performance.now() };
      }
      plan.cut();
      cam.cut(homeNow(f));
    }
    // He leaves from the seat that the server starts the launch from
    view.seatNow();
    const a = (angleDeg * Math.PI) / 180;
    s.restAngle = angleDeg;
    s.restAngles[`${s.course || s.level}|${s.launcher}`] = angleDeg;
    view.setRestAngle(angleDeg);
    sound.launch(s.launcher, pull);
    s.fired = { pull, angleDeg, launcher: s.launcher, speed: pull * powerNow() };
    s.heldLaunch = Boolean(hold);
    ff.openRun = false; // the full card and the meters come now
    // A new player's first launches on his track: a hard landing does not knock him out (first_five.js)
    const soft = s.course === "field" && !runUi.active() ? ff.soft() : 1;
    return send({
      cmd: "range_launch",
      dir: [Math.cos(a), Math.sin(a)],
      pull,
      launcher: s.launcher,
      ...(hold ? { hold: true } : {}),
      ...(soft > 1 ? { soft: Math.round(soft * 100) / 100 } : {}),
    });
  }

  function onCanvas(ev) {
    return ev.target === canvas;
  }

  /**
   * A press on Boop or the launcher (it aims) or in open space (it pans), in the view the player
   * sees: the play view in the stage intro (a press skips it), else the planning view.
   */
  function pressOnLauncher(ev) {
    const f = frames();
    if (!f) return true;
    const fr = s.intro ? homeNow(f) : plan.frame || homeNow(f);
    const r = canvas.getBoundingClientRect();
    const u = (ev.clientX - r.left) / Math.max(1, r.width);
    const v = (ev.clientY - r.top) / Math.max(1, r.height);
    const lp = view.launchAt || [s.rigX, rigY()];
    const c = drawnCom();
    return pressAims(frameAt(fr, u, v), [[c[0], c[1]], [lp[0], lp[1] + 0.3]], fr, r.width);
  }

  /**
   * The launcher is in the view that the player sees. A drag in open space then pulls the sling: the
   * drag is relative, so it can start anywhere. The view pans by a drag only when the launcher is
   * out of the view (the owner: a drag to launch must never move the screen).
   */
  function launcherInView() {
    const f = frames();
    if (!f) return true;
    const fr = s.intro ? homeNow(f) : plan.frame || homeNow(f);
    const lp = view.launchAt || [s.rigX, rigY()];
    return Math.abs(lp[0] - fr.cx) <= 0.5 * fr.w && Math.abs(lp[1] - fr.cy) <= 0.5 * fr.h;
  }

  /** The world point (x, y on the lane's plane) under the pointer, in the view the player sees. */
  function pointerWorld(ev) {
    const f = frames();
    if (!f) return null;
    const fr = s.intro ? homeNow(f) : plan.frame || homeNow(f);
    const r = canvas.getBoundingClientRect();
    return frameAt(fr, (ev.clientX - r.left) / Math.max(1, r.width), (ev.clientY - r.top) / Math.max(1, r.height));
  }

  function setCursor(c) {
    if (canvas.style.cursor !== c) canvas.style.cursor = c;
  }

  /** The cursor says what a press does: grab Boop (aim), or move the view (pan). */
  function hoverCursor(ev) {
    if ((s.phase !== "room" && s.phase !== "tally") || s.intro) return setCursor("");
    const toyCur = s.phase === "room" ? builder().cursor(ev) : "";
    if (toyCur && (builder().held || !pressOnLauncher(ev))) return setCursor(toyCur);
    setCursor(s.phase === "room" && (pressOnLauncher(ev) || launcherInView()) ? "grab" : "all-scroll");
  }

  function capture(id) {
    try {
      canvas.setPointerCapture?.(id);
    } catch {
      // fine without capture
    }
  }

  window.addEventListener(
    "pointerdown",
    (ev) => {
      if (!s.on || !onCanvas(ev)) return;
      ev.stopPropagation();
      ev.preventDefault();
      if (!drawer.hidden) drawer.hidden = true;
      lookUi.closePanels();
      if (ev.button === 2) {
        if (!s.aim && s.phase === "room" && builder().onDown(ev)) {
          hoverCursor(ev);
          return;
        }
        cancelAim();
        return;
      }
      if (ev.button !== 0) return;
      // The toy box first: a held toy goes down where the player clicks, a placed toy is grabbed.
      // A press on Boop or the launcher still aims when no toy is held
      if (s.phase === "room" && !s.intro && !s.aim && !s.pan && !builder().held && !pressOnLauncher(ev) && builder().onDown(ev)) {
        capture(ev.pointerId);
        hoverCursor(ev);
        return;
      }
      // The stage intro: a press skips it. On Boop or the launcher it aims at once (the drag is
      // relative: the cut to the launcher view under the pointer does not move the aim), and the
      // view comes back to him; in open space it pans
      // A piece of his machine in the hand and a press on Boop: the piece goes back, and the press aims
      if (s.phase === "room" && machine.active && machine.held && machine.held.id == null && machine.held.turn == null && pressOnLauncher(ev)) machine.cancel();
      const aims = s.phase === "room" && !builder().held && (pressOnLauncher(ev) || launcherInView());
      if (s.intro) skipIntro();
      if (s.phase === "room" && !s.aim && !s.pan && aims) {
        plan.goHome();
        s.aim = { id: ev.pointerId, x0: ev.clientX, y0: ev.clientY, pull: 0, angleDeg: s.restAngle, ok: false, back: false };
        capture(ev.pointerId);
        setCursor("grabbing");
        view.setAim({ pull: 0, angleDeg: s.restAngle, back: false, ok: false, speed: 0 });
      } else if ((s.phase === "room" || s.phase === "tally") && !s.aim && !s.pan) {
        s.pan = { id: ev.pointerId, x0: ev.clientX, y0: ev.clientY, x: ev.clientX, y: ev.clientY, moved: false };
        capture(ev.pointerId);
      } else if (s.phase === "flight") {
        setHold(true);
      }
    },
    { capture: true }
  );
  window.addEventListener(
    "pointermove",
    (ev) => {
      if (!s.on) return;
      if (s.aim && ev.pointerId === s.aim.id) {
        ev.stopPropagation();
        // A mouse button let go where the page did not see it (another window took the input): no
        // launch, the aim ends
        if (ev.pointerType === "mouse" && (ev.buttons & 1) === 0) {
          cancelAim();
          hoverCursor(ev);
          return;
        }
        aimUpdate(ev);
      } else if (builder().held && builder().onMove(ev)) {
        ev.stopPropagation();
        hoverCursor(ev);
      } else if (s.pan && ev.pointerId === s.pan.id) {
        ev.stopPropagation();
        // The view pans once the pointer has moved PLAN.dragPx (a click in open space does nothing),
        // and the stage then stays under the pointer
        const p = s.pan;
        if (!p.moved && Math.hypot(ev.clientX - p.x0, ev.clientY - p.y0) < PLAN.dragPx) return;
        if (!p.moved) setCursor("grabbing");
        p.moved = true;
        if (s.phase === "room") plan.drag(ev.clientX - p.x, ev.clientY - p.y, canvas.clientWidth || window.innerWidth);
        else if (s.phase === "tally") lookDrag(ev.clientX - p.x, ev.clientY - p.y);
        p.x = ev.clientX;
        p.y = ev.clientY;
      } else if (onCanvas(ev)) {
        ev.stopPropagation();
        builder().onMove(ev);
        hoverCursor(ev);
      }
    },
    { capture: true }
  );
  const up = (ev) => {
    if (!s.on) return;
    if (builder().held && builder().onUp(ev)) {
      ev.stopPropagation();
      try {
        canvas.releasePointerCapture?.(ev.pointerId);
      } catch {
        // not captured
      }
      hoverCursor(ev);
      return;
    }
    if (s.aim && ev.pointerId === s.aim.id) {
      ev.stopPropagation();
      const a = s.aim;
      const willFire = ev.type === "pointerup" && a.ok && s.phase === "room";
      cancelAim(!willFire);
      // The Space key held in the pull goes with the launch, as each other pose key does
      if (willFire) fire(a.pull, a.angleDeg, s.keyHold);
      hoverCursor(ev);
      return;
    }
    if (s.pan && ev.pointerId === s.pan.id) {
      ev.stopPropagation();
      try {
        canvas.releasePointerCapture?.(s.pan.id);
      } catch {
        // not captured
      }
      // A click with a toy from the tray: the toy goes down there (a drag panned the view)
      if (!s.pan.moved && ev.type === "pointerup" && s.phase === "room" && builder().held) builder().clickPlace(ev);
      s.pan = null;
      hoverCursor(ev);
      return;
    }
    if (s.phase === "flight" && s.hold && !s.keyHold) {
      ev.stopPropagation();
      setHold(false);
    }
  };
  window.addEventListener("pointerup", up, { capture: true });
  window.addEventListener("pointercancel", up, { capture: true });
  // The aim keeps its pointer off the page: the canvas holds the capture while the button is down
  // (a lost capture comes back; the pointer's own up or cancel ends the aim)
  canvas.addEventListener("lostpointercapture", (ev) => {
    if (s.on && s.aim && ev.pointerId === s.aim.id) capture(ev.pointerId);
  });
  window.addEventListener(
    "wheel",
    (ev) => {
      if (s.on && onCanvas(ev)) {
        ev.stopPropagation();
        ev.preventDefault();
        if (s.phase !== "room" || s.intro || s.overview) return;
        // One notch (100 px, 3 lines) is one PLAN.wheelStep: down goes wider, up closer
        const px = ev.deltaMode === 1 ? ev.deltaY * 33 : ev.deltaMode === 2 ? ev.deltaY * 600 : ev.deltaY;
        const steps = Math.max(-3, Math.min(3, px / 100));
        // During the aim: round the launcher (Boop keeps his place on the page and the pull its room)
        if (s.aim) {
          plan.zoomHome(steps);
          return;
        }
        const r = canvas.getBoundingClientRect();
        const u = (ev.clientX - r.left) / Math.max(1, r.width);
        const v = (ev.clientY - r.top) / Math.max(1, r.height);
        plan.zoom(steps, u, v);
      }
    },
    { capture: true, passive: false }
  );
  window.addEventListener(
    "contextmenu",
    (ev) => {
      if (s.on && onCanvas(ev)) ev.preventDefault();
    },
    { capture: true }
  );
  for (const name of ["touchstart", "touchmove", "touchend"]) {
    window.addEventListener(
      name,
      (ev) => {
        if (s.on && onCanvas(ev)) ev.stopPropagation();
      },
      { capture: true, passive: true }
    );
  }

  function typing(t) {
    return t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT");
  }

  window.addEventListener(
    "keydown",
    (ev) => {
      if (!s.on || typing(ev.target)) return;
      const code = ev.code;
      if (runUi.keydown(ev)) return; // a run's panel has the keys while it shows
      if (tpUi.keydown(ev)) return; // the pick on his track has the keys while it shows
      if (shop.isOpen) {
        // The shop's screen has the keys: Escape closes it (Tab, Space and Enter work its buttons)
        ev.stopPropagation();
        if (code === "Escape") {
          ev.preventDefault();
          shop.close();
        }
        return;
      }
      if (goals.isOpen) {
        // The Goals page has the keys, as the shop: Escape closes it
        ev.stopPropagation();
        if (code === "Escape") {
          ev.preventDefault();
          goals.close();
        }
        return;
      }
      const plain = !ev.ctrlKey && !ev.metaKey && !ev.altKey;
      // The acts of his body: in flight, and while the pull is held (a key held through the launch holds)
      const actName = ACT_KEYS[code] || "";
      const actKey = Boolean(actName) && plain && !farOn() && (s.phase === "flight" || Boolean(s.aim));
      const pan = Boolean(PAN_KEYS[code]) && !actKey && (s.phase === "room" || s.phase === "tally") && plain;
      const pitchKey = code in PITCH_KEYS && s.phase === "flight" && plain;
      const burnKey = BURN_KEYS.includes(code) && s.phase === "flight" && plain;
      const tenseKey = code === "KeyA" && s.phase === "flight" && farOn() && plain; // the ball, as on a stage
      const mine = pan || pitchKey || burnKey || tenseKey || actKey || ["Space", "Enter", "KeyR", "KeyV", "Tab", "Digit1", "Digit2", "Escape"].includes(code);
      // The air key in flight is input.js's (it sends the puff): the Range only lights its chip
      if (code === "KeyD" && plain && s.phase === "flight") s.airKey = true;
      if (!mine) return;
      ev.preventDefault();
      ev.stopPropagation();
      if (pitchKey) {
        // Held: the nose tips while it is down, and he spreads (the wing is what the tip steers)
        s.pitchKeys.add(code);
        sendPitch();
        if (!s.hold) {
          s.arrowHold = true;
          setHold(true);
        }
        return;
      }
      if (burnKey) {
        // Held: the rocket on his back burns while it is down (the server says no with no rocket)
        s.burnKeys.add(code);
        setBurn(true);
        return;
      }
      if (pan) {
        // A tip key held from the flight into the card repeats: it must not move the view (a new press pans)
        if (ev.repeat && !s.panKeys.has(code)) return;
        // Held: the planning view pans while it is down (a press in the intro skips it)
        if (s.intro) skipIntro();
        s.panKeys.add(code);
        return;
      }
      if (ev.repeat) return;
      if (s.intro && code !== "Tab" && skipIntro()) return;
      if (code === "Tab") {
        if (!levelRow()?.endless) s.overview = true;
        return;
      }
      if (code === "Escape") {
        if (replay.active) stopReplay(true);
        else if (builder().held) builder().cancel();
        else if (s.aim) cancelAim();
        else drawer.hidden = true;
        lookUi.closePanels();
        return;
      }
      if (code === "Digit1") return pickLauncher("sling");
      if (code === "Digit2") return pickLauncher("cannon");
      if (code === "KeyV" && (s.phase === "tally" || replay.hasClip())) {
        startReplay();
        return;
      }
      if (code === "KeyR" && (s.phase === "flight" || s.phase === "tally" || replay.active)) {
        releaseFlightKeys();
        if (s.keyHold) s.keyHold = false;
        if (s.hold) setHold(false);
        s.keyTense = false;
        setTense(false);
        again();
        return;
      }
      if (tenseKey) {
        s.keyTense = true;
        setTense(true);
        return;
      }
      if (actKey) {
        setAct(actName, true);
        return;
      }
      if (s.phase === "tally") {
        // Space after a look away first brings the view back to Boop, as before the launch
        if (code === "Space" && s.lookAway) look.home();
        else if (code === "Enter") (!runUi.active() && (cardNow().next || longOffer(cardNow()) || poseOffer()) ? next : again)();
        else primary();
        return;
      }
      if (s.phase === "room" && code === "Space") {
        // In the pull the view is at the launcher: the key is the spread, held through the launch
        if (s.aim) s.keyHold = true;
        else plan.goHome();
        return;
      }
      if (s.phase === "flight" && code === "Space") {
        s.keyHold = true;
        setHold(true);
      }
    },
    { capture: true }
  );
  window.addEventListener(
    "keyup",
    (ev) => {
      if (!s.on) return;
      if (s.panKeys.delete(ev.code)) {
        ev.preventDefault();
        ev.stopPropagation();
      }
      if (ev.code === "Tab") {
        s.overview = false;
        ev.preventDefault();
        ev.stopPropagation();
      }
      if (ev.code === "Space" && s.keyHold) {
        s.keyHold = false;
        ev.stopPropagation();
        // (a key that comes up before the first tick of the flight: the server holds since the launch)
        if (s.heldLaunch) s.hold = true;
        s.heldLaunch = false;
        if (s.pitchKeys.size > 0) s.arrowHold = true; // a tip key still down keeps him spread
        else setHold(false);
      }
      if (s.pitchKeys.delete(ev.code)) {
        ev.preventDefault();
        ev.stopPropagation();
        sendPitch();
        if (s.pitchKeys.size === 0 && s.arrowHold) {
          s.arrowHold = false;
          if (!s.keyHold) setHold(false);
        }
      }
      if (s.burnKeys.delete(ev.code)) {
        ev.preventDefault();
        ev.stopPropagation();
        if (s.burnKeys.size === 0) setBurn(false);
      }
      if (ev.code === "KeyA" && s.keyTense) {
        s.keyTense = false;
        ev.stopPropagation();
        setTense(false);
      }
      const actName = ACT_KEYS[ev.code];
      if (actName && s.acts[actName]) {
        ev.stopPropagation();
        setAct(actName, false);
      }
      if (ev.code === "KeyD") s.airKey = false;
    },
    { capture: true }
  );
  window.addEventListener("blur", () => {
    s.overview = false;
    s.airKey = false;
    s.panKeys.clear();
    releaseFlightKeys();
    if (s.keyHold) {
      s.keyHold = false;
      if (s.heldLaunch) s.hold = true;
      s.heldLaunch = false;
      setHold(false);
    }
    if (s.keyTense) {
      s.keyTense = false;
      setTense(false);
    }
    setAct("curl", false);
    setAct("brace", false);
  });
  window.addEventListener("resize", () => {
    s.framesKey = "";
    refreshUi();
  });

  // ---- Per frame -------------------------------------------------------------------
  function trackCom(dt) {
    const c = scene._comPos;
    // The Far Field: his true place is his place in the snapshot plus the snapshot's origin
    const fo = farOn() ? state.currSnap?.far : null;
    const x = c[0] + (fo ? fo.x0 : 0);
    const y = c[1] + (fo ? fo.y0 : 0);
    const z = c[2];
    if (!s.hasCom || !(dt > 0)) {
      s.com = [x, y, z];
      s.vel = [0, 0, 0];
      s.hasCom = true;
      return;
    }
    const vx = (x - s.com[0]) / dt;
    const vy = (y - s.com[1]) / dt;
    const vz = (z - s.com[2]) / dt;
    if (Math.hypot(vx, vy, vz) > (fo ? 1500 : 150)) {
      s.vel = [0, 0, 0];
      s.rawVel = [0, 0, 0];
    } else {
      s.rawVel = [vx, vy, vz];
      const a = 1 - Math.exp(-dt / 0.06);
      s.vel[0] += (vx - s.vel[0]) * a;
      s.vel[1] += (vy - s.vel[1]) * a;
      s.vel[2] += (vz - s.vel[2]) * a;
    }
    s.com = [x, y, z];
    // The top of the flight, for the payout
    if (s.phase === "flight" && !replay.active && (!s.apex || y > s.apex[1])) s.apex = [x, y];
  }

  /**
   * The Boop cam's frame (boop_cam.js): on his track it shows him from the sling to the rest after
   * the run. Its camera looks at his middle (the torso and the pelvis as the view draws them), and
   * the frame takes his drawn size and stretch (range_far.js HERO, StretchSpring).
   */
  function stepBoopCam(dt, pos, farBody = s.farBody) {
    const on = farOn() && Boolean(pos) && !s.intro && !s.overview && (s.phase === "room" || s.phase === "flight" || s.phase === "tally") && !shop.isOpen;
    let core = null;
    if (on) {
      const a = view.partCentre(1);
      const b = view.partCentre(2);
      if (Number.isFinite(a[0]) && Number.isFinite(b[0]) && (a[0] || a[1] || b[0] || b[1])) core = [0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]), 0.5 * (a[2] + b[2])];
    }
    boopCam.update(dt, {
      on,
      core,
      size: farBody ? farBody.g : 1,
      stretch: farBody ? farBody.s : 1,
      roots: [
        scene.skinMesh,
        scene.interiorMesh,
        scene.phongSkinMesh,
        scene.faceGroup,
        view.gearGroup,
        view.look?.hurt?.group,
        bodyToys.root,
        runMarks.root,
        s.phase === "room" ? view.launchers : null, // the sling while he sits in it
      ],
      topPx: s.bandH || 52,
    });
  }

  /** His head's drawn radius (m): the view's measure of his head, times his drawn size (the Far Field). */
  function headRadius() {
    const m = view.bodyM;
    const g = m ? Math.hypot(m[0], m[1], m[2]) : 1;
    return (Number(view._radius?.[0]) || 0.08) * (g > 0 ? g : 1);
  }

  function update(nowMs) {
    const real = s.lastMs > 0 ? Math.max(0, (nowMs - s.lastMs) / 1000) : 1 / 60;
    const dt = Math.min(0.1, real);
    s.lastMs = nowMs;
    if (!s.on) {
      meters.update(null);
      boopCam.hide();
      return;
    }
    updateMeters(nowMs);
    if (replay.active && s.replaySample) {
      const rs = s.replaySample;
      const meta = rs.meta;
      s.com = meta.com.slice();
      s.vel = meta.vel.slice();
      const freshBreaks = view.stepReplayBarriers(meta.broken, meta.met, meta.damage, meta.goalBars, meta.vel, meta.com);
      for (let i = 0; i < freshBreaks.length; i++) {
        sound.breakBarrier(freshBreaks[i].mat);
        s.replayBreakSounds = (s.replayBreakSounds || 0) + 1;
      }
      for (let i = 0; i < rs.events.length; i++) dispatchRangeEvent(rs.events[i], true);
      updateCamera(nowMs, Math.min(TRACK.maxDtS, real));
      view.holdBoop = false;
      view.setFrame(cam.cx, cam.w, cam.h, FOV);
      view.update(rs.simDt, meta.pos, meta.com, true, cam.cx, {
        vel: meta.vel,
        hold: meta.hold,
        glide: meta.glide,
        inFlight: meta.inFlight,
        detachedLimbs: meta.detachedLimbs,
        slabs: meta.slabs,
        far: meta.far,
        wreckPrev: null,
        wreckCurr: meta.wreck || null,
      });
      view.farField.update(rs.simDt, farViewState(meta.com, meta.farState, meta.inFlight));
      stepBoopCam(dt, meta.pos, meta.far); // (the replay's own drawn size)
      scene._applyCamera();
      if (s.sampling) sample(nowMs);
      if (rs.finished) stopReplay(true);
      return;
    }
    trackCom(dt);
    stepFar(dt);
    updateCamera(nowMs, Math.min(TRACK.maxDtS, real)); // the camera on real time (a slow page too)
    // The aim's arrow keeps its size on the page while the zoom eases (the wheel during the aim)
    const liveAim = s.aim || s.testAim;
    if (!liveAim) view.setAim(null);
    else if (Math.abs(zoomNow() - (liveAim.zoom || 0)) > 1e-4) {
      liveAim.zoom = zoomNow();
      view.setAim(aimForView(liveAim));
    }
    view.holdBoop = s.phase === "room";
    if (s.phase === "room") view.setSeatSync(seatSyncNow(nowMs));
    const pos = state.interpPos && state.nVerts > 0 ? state.interpPos : null;
    view.setFrame(cam.cx, cam.w, cam.h, FOV);
    toys.setShown(s.phase === "room" && !s.intro && !s.overview && !s.aim && !shop.isOpen);
    toyView.update(dt);
    machine.setShown(s.phase === "room" && !s.intro && !s.overview && !s.aim && !shop.isOpen && ff.shows("tray") && !tpUi.panelOpen());
    // (the first launch, and the launch after his first piece is down: now pull)
    const ffStage = ff.stage();
    const pullStep = ffStage === "pull" || (ffStage === "pad" && ff.pieces.length > 0 && !machine.held);
    const pullOn = ff.active && pullStep && s.on && s.course === "field" && s.phase === "room" && !s.aim && !s.intro && !s.overview && !shop.isOpen && !tpUi.panelOpen() && card.hidden;
    let pullAt = null;
    if (pullOn && view.launcherPoints) {
      const lp = view.launcherPoints();
      pullAt = lp?.pouch ? scene.projectToScreen(lp.pouch[0], lp.pouch[1], lp.pouch[2]) : null;
    }
    pullHint.update(dt, pullOn, pullAt, 0.7 * fullDragPx(), 32);
    if (s.on && document.body.classList.contains("ff-boot")) document.body.classList.remove("ff-boot");
    machine.update(dt);
    machineView.setAct(s.on && s.course === "field" ? state.currSnap?.machine || null : null);
    machineView.group.visible = s.on && s.course === "field";
    machineView.revealX = tour.active ? tour.revealX : Infinity;
    machineView.update(dt, s.phase === "flight");
    tpFlags.update(dt, machineView, tpUi.state(), s.on && s.course === "field" && !runUi.active());
    runMarks.update(dt, s.on && pos ? (i) => view.partCentre(i) : null, headRadius());
    if (state.topoEpoch !== paintEpoch) {
      paintEpoch = state.topoEpoch; // a new body: its skin has no paint yet
      paintSkin();
    }
    const pil = s.on ? state.currSnap?.pilot || null : null;
    if (pil) bodyToys.setFuel(pil.fuel, pil.tier);
    else bodyToys.setFuel(1, s.course === "field" ? Number(s.kit?.tiers?.booster ?? 1) : 1);
    const drawnG = matrixSize(view.bodyM); // his drawn size (the Far Field draws him bigger)
    bodyToys.setDrawnSize(drawnG);
    bodyToys.update(dt, s.on && pos ? (i) => view.partCentre(i) : null);
    const tiers = s.kit?.tiers;
    const dc = pos && s.on ? drawnCom() : null;
    const at = dc ? screenOf(dc[0], dc[1]) : null;
    const top = dc ? screenOf(dc[0], dc[1] + 0.3 * drawnG) : null; // his radius on the page
    hints.update(dt, {
      at,
      radiusPx: at && top ? Math.abs(at.y - top.y) : 0,
      minY: (s.bandH || 0) + 24, // (under the top band)
      flying: s.on && s.phase === "flight" && !replay.active && !shop.isOpen,
      dir: (s.vel?.[0] ?? 1) < -0.5 ? -1 : 1,
      spreadOwned: !tiers || tiers.pose_spread === undefined || Number(tiers.pose_spread) >= 1,
      boostOwned: Boolean(pil?.booster && pil.fuel > 0),
      spread: s.hold,
      pitch: s.pitchV,
      burn: Boolean(pil?.burn),
    });
    view.update(dt, pos, s.com, true, cam.cx, {
      vel: s.vel,
      hold: s.hold,
      glide: s.glide,
      inFlight: s.phase === "flight",
      detachedLimbs: state.interpDetachedLimbs,
      slabs: state.interpSlabs,
      far: s.farBody,
      wreckPrev: state.prevSnap,
      wreckCurr: state.currSnap,
    });
    view.farField.update(dt, farViewState(pos ? s.com : null, s.farAt, s.phase === "flight"));
    stepBoopCam(dt, pos);
    const spreadKey = s.hold || (Boolean(s.aim) && s.keyHold); // (lit in the pull too: the key goes with the launch)
    if (farOn()) flightUi.setMoves(spreadKey, s.tense);
    else flightUi.setActs(spreadKey, s.acts.curl, s.acts.brace);
    flightUi.setAir(s.airKey && s.phase === "flight");
    flightUi.setPilot(s.on ? state.currSnap?.pilot || null : null, s.phase);
    if (replay.recording && pos && state.currSnap) {
      const gSnap = view.snapshotGoals();
      const brokenSet = new Set([...(s.broken || []), ...gSnap.broken]);
      const metSet = new Set([...(s.met || []), ...gSnap.met]);
      replay.record(nowMs / 1000, {
        frame: state.drawnFrame,
        pos,
        anchors: state.interpAnchors,
        nAnchors: state.currSnap.anchors ? state.currSnap.anchors.length / 3 : 0,
        bodies: state.currSnap.bodies,
        gravity: state.currSnap.gravity,
        com: s.com,
        vel: s.vel,
        hold: s.hold,
        glide: s.glide,
        inFlight: s.phase === "flight",
        detachedLimbs: state.interpDetachedLimbs,
        slabs: state.interpSlabs,
        wreck: wreckRecord(state.currSnap),
        broken: Array.from(brokenSet),
        met: Array.from(metSet),
        damage: s.damage,
        goalBars: gSnap.goalBars,
        far: s.farBody,
        farState: s.farAt,
      });
    }
    // The mark on Boop in a wider view, before the launch (BOOP_MARK)
    {
      const show = s.phase === "room" && !s.intro && !s.overview;
      // (the Far Field in flight needs no mark: his picture grows with the wide view, range_far.js HERO)
      const z = zoomNow(); // the view's width over the play view's
      const dc = show ? drawnCom() : null;
      view.setBoopMark(show ? boopMarkAlpha(z) : 0, dc ? dc[0] : 0, dc ? dc[1] : 0, z);
    }
    if (s.course || !flightUi.mapWrap.hidden) {
      flightUi.drawFrame({
        courseRow: s.course ? levelRow() : null,
        rigX: s.rigX,
        rigY: rigY(),
        com: s.com,
        phase: s.phase,
        broken: s.broken,
        met: s.met,
        bestM: s.fieldBestM,
        goalM: runGoalM(),
        zoom: farOn() && farCam.on ? farCam.k : 1,
        caught: farOn() ? view.farField.caught : null,
        ...barTruth(),
      });
    }
    updateGoalSign();
    keepCardClear();
    scene._applyCamera();
    updatePanUi();
    if (s.sampling) sample(nowMs);
  }

  /**
   * The way back, the edge tabs and the aim gauge, each frame (range_pan.js, range_gauge.js): "Back
   * to Boop" shows while the view is away from him (before the launch and after the run), a tab at
   * each side with more stage to see (dim during the aim: the keys pan then), the gauge during the aim.
   */
  function updatePanUi() {
    const f = frames();
    const [pw, ph] = pageSize();
    const open = Boolean(f) && !s.intro && !s.overview;
    const room = open && s.phase === "room";
    const tally = open && s.phase === "tally";
    if (tally) look.setBase(cam.frame); // the follow's frame until the player looks away
    const away = (room && plan.away) || (tally && look.away(f.launcher.w));
    if (homeBtn.hidden === away) homeBtn.hidden = !away;
    // Under the card, Space is "Back to Boop" while the look is away (and not on its way back)
    const lookAway = tally && away && (look.gx !== 0 || look.gy !== 0);
    if (lookAway !== s.lookAway) {
      s.lookAway = lookAway;
      renderCard();
    }
    homeKbd.style.display = room || lookAway ? "" : "none"; // the page's kbd style beats the hidden attribute
    const edges = room ? planEdges(plan) : tally ? look.edges(f.box, homeNow(f).floorCy) : { left: false, right: false };
    tabs.update({ ...edges, hint: Boolean(s.aim) }, PAN_TAB.topFrac * ph);
    // A stage that opens with its first goal past the view's edge (START.capZoom): the tab on that
    // side pulses once, when the stage is open to play (after the intro)
    if (s.tabPulse && room && !s.aim) {
      const side = f.goalHidden && f.goal ? (0.5 * (f.goal.x0 + f.goal.x1) > cam.frame.cx ? "right" : "left") : "";
      if (!side || plan.away || tabs.pulse(side)) s.tabPulse = false;
    }
    const a = room ? s.aim || s.testAim : null;
    if (!a) return gauge.update(null);
    // The dial at Boop's seat at rest (it holds while he is drawn back); the ghost is the launcher's own
    const [lx, ly] = view._launchWorld();
    const seat = view.seatAt(s.restAngle, 0);
    const c = screenOf(lx + seat.x, ly + seat.y);
    const gh = s.ghost && s.ghost.launcher === s.launcher ? ghostNow() : null;
    gauge.update({
      cx: c.x,
      cy: c.y,
      pageW: pw,
      pageH: ph,
      topPx: s.bandH,
      range: aimRange(),
      angleDeg: a.angleDeg,
      pull: a.pull,
      pullMin: Number(s.hello?.pull_min) || 0.08,
      zone: zoneNow(),
      ghost: gh ? { angleDeg: gh.angleDeg, pull: gh.pull, colour: `#${view.ghostColour().toString(16).padStart(6, "0")}` } : null,
    });
  }

  /** A drag in open space after the run: the look (range_pan.js) keeps the stage under the pointer. */
  function lookDrag(dx, dy) {
    const f = frames();
    if (!f) return;
    look.setBase(cam.frame);
    look.drag(dx, dy, canvas.clientWidth || window.innerWidth, f.box, homeNow(f).floorCy);
  }

  /** The seat of the current aim and pull (world x, y), as the server will start the launch there. */
  function seatWant() {
    const a = view._aimNow || { angleDeg: 0, pull: 0 };
    const p = view.seatAt(a.angleDeg, a.pull);
    const [lx, ly] = view._launchWorld();
    return [lx + p.x, ly + p.y];
  }

  function sample(nowMs) {
    const c = scene.camera;
    c.updateMatrixWorld();
    const e = c.matrixWorld.elements;
    const right = [e[0], e[1], e[2]];
    const upv = [e[4], e[5], e[6]];
    s.samples.push({
      t: nowMs / 1000,
      x: c.position.x,
      y: c.position.y,
      z: c.position.z,
      fov: c.fov,
      roll: Math.atan2(right[1], upv[1]),
      phase: s.phase,
      look: look.active, // the player's look after the run holds the view (the follow waits)
      intro: introPhase(nowMs),
      overview: s.overview,
      boopPx: boopHeightPx(),
      boopScalePx: boopScalePx(),
      ax: cam.ax, // the follow's own acceleration (m/s^2): proof 2 bounds it
      ay: cam.ay,
      com: [s.com[0], s.com[1]], // Boop's centre (proof 2: each drag sends him forward)
    });
  }

  /**
   * Boop's size at the camera's scale in CSS px: his standing height (measured while he stands at
   * the launcher) times the screen's pixels per metre at his place. RANGE.md section 9 proof 2.
   */
  function boopScalePx() {
    const restH = Number(s.hello?.seat?.rest_h_m) || s.restH;
    if (!(restH > 0) || !s.hasCom) return 0;
    const dc = drawnCom();
    const a = scene.projectToScreen(dc[0], dc[1] - 0.5, dc[2]);
    const b = scene.projectToScreen(dc[0], dc[1] + 0.5, dc[2]);
    return restH * Math.abs(a.y - b.y);
  }

  /** Boop's size on the screen in CSS px: the larger of the width and the height of his surface. */
  function boopHeightPx() {
    const pos = state.interpPos;
    const n = Math.min(view.parts.surf.length || state.nVerts, state.nVerts);
    if (!pos || !(n > 0)) return 0;
    let x0 = Infinity;
    let x1 = -Infinity;
    let y0 = Infinity;
    let y1 = -Infinity;
    let zs = 0;
    const M = view.bodyM; // the seat's render transform: his size as drawn
    let r0 = Infinity;
    let r1 = -Infinity;
    for (let i = 0; i < n; i++) {
      let x = pos[3 * i];
      let y = pos[3 * i + 1];
      if (y < r0) r0 = y;
      if (y > r1) r1 = y;
      if (M) {
        const q = applyMatrix(M, [x, y, pos[3 * i + 2]]);
        x = q[0];
        y = q[1];
      }
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
      zs += pos[3 * i + 2];
    }
    const z = zs / n;
    if (s.phase === "room" && !s.intro) s.restH = Math.max(s.restH || 0, r1 - r0); // his own height, not the drawn squash
    const xm = 0.5 * (x0 + x1);
    const ym = 0.5 * (y0 + y1);
    const a = scene.projectToScreen(xm, y0, z);
    const b = scene.projectToScreen(xm, y1, z);
    const c = scene.projectToScreen(x0, ym, z);
    const d = scene.projectToScreen(x1, ym, z);
    return Math.max(Math.abs(a.y - b.y), Math.abs(c.x - d.x));
  }

  layout();
  refreshUi();
  requestAnimationFrame(() => refreshUi());

  // ---- Hooks -------------------------------------------------------------------
  const api = {
    /** The end-of-run record (SCENE.range.last_run). Returns an unsubscribe. */
    onRunEnd(cb) {
      runEndListeners.add(cb);
      return () => runEndListeners.delete(cb);
    },
    getState() {
      const now = performance.now();
      return {
        toybox: toys.state(),
        machine: machine.state(),
        first: { ...ff.state(), cap: ff.cap(zoneNow()), pullHint: pullHint.on, town: town.el.hidden ? "" : town.el.textContent },
        bodyToys: bodyToys.stats(),
        // A run with picks (SCENE.range.runmode), the marks on his body and his head's drawn radius
        run: s.runmode,
        runMarks: [...runMarks.marks.keys()],
        headR: headRadius(),
        rigX: s.rigX,
        rigY: rigY(),
        on: s.on,
        phase: s.phase,
        level: s.level,
        course: s.course,
        coursesOpen: s.coursesOpen.slice(),
        freeKit: s.freeKit,
        glide: s.glide,
        fieldBestM: s.fieldBestM,
        distM: s.phase === "room" ? 0 : Math.max(0, s.com[0] - s.rigX),
        levelsOpen: s.levelsOpen,
        launcher: s.launcher,
        launchers: s.launchers.slice(),
        intro: introPhase(now),
        overview: s.overview,
        frame: { ...cam.frame },
        plan: { away: plan.away, frame: plan.frame ? { ...plan.frame } : null, goal: [plan.gx, plan.gy, plan.gw], zoom: plan.zr ?? s.frames?.start ?? 1 },
        start: s.frames ? { zoom: s.frames.start, fit: s.frames.fit, hidden: Boolean(s.frames.goalHidden), goal: s.frames.goal } : null, // the zoom the stage opens at, the zoom that shows its first goal, and the goal's box
        look: { active: look.active, base: look.base ? { ...look.base } : null, off: [look.ox, look.oy], goal: [look.gx, look.gy] }, // the look after the run
        tour: tour.active ? { t: tour.t, len: tour.length, revealX: tour.revealX } : null, // the pan along his machine (machine_tour.js)
        tabs: { ...tabs.shown, held: s.tabDir, home: !homeBtn.hidden, homeKey: homeKbd.style.display !== "none", lookAway: s.lookAway, pulses: tabs.pulses }, // the edge tabs shown, the one held, and the way back
        gauge: gauge.last ? JSON.parse(JSON.stringify(gauge.last)) : null, // the aim gauge shown (CSS px)
        home: s.frames ? homeNow(s.frames) : null, // the play view at the player's zoom
        frames: s.frames ? JSON.parse(JSON.stringify(s.frames)) : null,
        com: s.com.slice(),
        hold: s.hold,
        acts: { ...s.acts }, // the act keys that are down (server/range_acts.py)
        aim: s.aim ? { pull: s.aim.pull, angleDeg: s.aim.angleDeg, ok: s.aim.ok } : null,
        ghost: s.ghost
          ? { ...s.ghost, pullNow: ghostPull(s.ghost, powerNow()), kind: ghostKind(s.ghost.result), visible: view.ghost.visible, colour: view.ghostColour() }
          : null,
        zone: zoneNow(), // the hurt zone of the launcher now (kit.launch_zone)
        brace: scene.bodyBrace ? scene.bodyBrace.level : 0, // the fear on Boop's face in the seat (0..1)
        aimArrow: view.aimArrowWorld(), // the live aim's arrow (world x, y: {pts, tip, dir, lengthM}), null when no aim shows
        gear: gearLevels(),
        launcherTier: { ...view.launcherTier },
        gearShown: {
          helmet: view.gearGroup.visible && view.helmet.visible,
          chestpad: view.gearGroup.visible && view.vest.visible,
          kneepads: view.gearGroup.visible && view.knees[0].visible,
        },
        card: card.hidden
          ? null
          : {
              line: cardLine.textContent,
              readout: readout.state(),
              pay: payAmt.textContent,
              offer: shop.offer.textContent,
              next: !nextBtn.hidden,
              medals: [...cardMedals.children].map((d) => ({ track: d.dataset.track, tier: Number(d.dataset.tier), text: d.textContent })),
              goal: cardGoal.hidden ? "" : cardGoal.textContent,
              crew: cardCrew.hidden ? "" : cardCrew.textContent,
            },
        goals: {
          open: goals.isOpen,
          button: !goals.button.hidden,
          fresh: goals.fresh,
          model: goals.model ? JSON.parse(JSON.stringify(goals.model)) : null,
        },
        shop: { open: shop.isOpen, button: !shop.button.hidden, model: shop.model ? JSON.parse(JSON.stringify(shop.model)) : null },
        lastRun: s.lastRun ? JSON.parse(JSON.stringify(s.lastRun)) : null,
        meters: meters.state(),
        meterHit: s.meters?.hit ? { ...s.meters.hit } : null,
        money: s.money,
        pill: pill.el.textContent,
        payout: { ...payout.state(), pending: pillPending, apex: s.apex ? s.apex.slice() : null },
        debris: view.debrisLive(),
        lightDebris: view.debrisLightLive(),
        dustPuffs: view.look?.fx?.puffs ? view.look.fx.puffs.filter((p) => p.sp.visible).length : 0,
        goalBars: view.snapshotGoals().goalBars,
        slabs: view.slabs ? view.slabs.liveCount() : 0,
        wreck: { blocks: view.wreck.live, arcs: view.wreck.arcs.children.length, planning: view.wreck.planning, card: !wreckCard.el.hidden },
        slabHitBoop: view.slabs ? view.slabs.hasBoopHit() : false,
        cracks: view.slabs ? view.slabs.crackedCount() : 0,
        crackMarks: view.slabs ? view.slabs.crackCount() : 0,
        damage: { ...s.damage },
        replay: { ...replay.getState(), breakSounds: s.replayBreakSounds || 0 },
        breaks: view.breaks || 0,
        band: s.bandH,
        cardRect: card.hidden ? null : (({ left, top, right, bottom }) => ({ left, top, right, bottom }))(card.getBoundingClientRect()),
        seat: {
          mode: view.beat.mode,
          matrix: view.bodyM ? view.bodyM.slice() : null,
          drawnCom: drawnCom(),
          launcher: view.launcherName,
          want: seatWant(), // the seat of the current aim (world x, y): proof 2 checks that he sits there
        },
        camAccel: [cam.ax, cam.ay],
        camVel: [cam.vx, cam.vy],
        settle: { on: settle.on, done: settle.done }, // a long course: the view's settle on Boop after the run
        runHurt: s.runHurt,
        far: farOn()
          ? { at: s.farAt ? { ...s.farAt } : null, body: s.farBody ? { ...s.farBody } : null, cam: { on: farCam.on, k: farCam.k }, tense: s.tense, view: view.farField.debug(), frame: cam.frame }
          : null,
        bar: flightUi.distPill.hidden ? null : { now: flightUi.distNow.textContent, best: flightUi.distBest.textContent },
        goalSign: goalEl.classList.contains("on") ? { ...(s.goalSign || {}) } : null,
        boopPx: boopHeightPx(),
        boopScalePx: boopScalePx(),
        restH: s.restH || 0,
        overrideOn: s.overrideOn,
      };
    },
    /** Test hook (the pictures): play the payout of the last run again. The money and the log do not change. */
    showPayout() {
      if (!s.lastRun?.pay) return 0;
      payRun(s.lastRun, true);
      return payout.state().last?.motes || 0;
    },
    /** Test hook (the seat proof): the launcher's drawn pouch, fork tips and plate on the screen (CSS px). */
    /** The Boop cam's state (boop_cam.js stats). */
    boopCam() {
      return boopCam.stats();
    },
    launcherScreen() {
      const p = view.launcherPoints();
      const sc = (q) => scene.projectToScreen(q[0], q[1], q[2]);
      return { pouch: sc(p.pouch), tips: p.tips.map(sc), straps: p.straps.map((e) => e.map(sc)), plate: sc(p.plate) };
    },
    /** Clean read-only 3D launcher rig geometry interface (frames, parametric pouch, band endpoints). */
    getLauncherRigData() {
      return view.getLauncherRigData();
    },
    /** Test/proof hook: place a debug camera (e.g. 3/4 view) or null to restore normal side view. */
    setDebugCamera(opts) {
      s.debugCam = opts ? { pos: opts.pos.slice(), target: opts.target.slice(), fov: opts.fov } : null;
      scene._applyCamera();
    },
    /** Test/proof hook: render one exact WebGL frame and return its PNG data URL (frame-accurate release capture). */
    captureCanvasDataUrl() {
      scene._applyCamera();
      scene.render();
      return scene.renderer.domElement.toDataURL("image/png");
    },
    /** Test/proof hook: drive exact server + client aim directly (angleDeg, pull, optional launcher). */
    async setAimState(angleDeg, pull, launcher = s.launcher) {
      if (s.intro) skipIntro();
      const p = Math.max(0, Math.min(1, Number(pull) || 0));
      const ang = Number(angleDeg) || 0;
      const prom = connection.sendCommand({ cmd: "range_aim", launcher, angle_deg: ang, pull: p });
      const seq = connection.seq >>> 0;
      s.aimHistory.push({ seq, launcher, angleDeg: ang, pull: p });
      if (s.aimHistory.length > 64) s.aimHistory.shift();
      s.aimLastSentKey = `${launcher}|${ang.toFixed(2)}|${p.toFixed(4)}`;
      const res = await prom;
      const aimObj = p > 0 ? { pull: p, angleDeg: ang, ok: p >= (Number(s.hello?.pull_min) || 0.08), back: true, zoom: zoomNow() } : null;
      s.testAim = aimObj;
      view.setAim(aimObj ? aimForView(aimObj) : null);
      return res;
    },
    /**
     * Test hook (the seat proof): draw Boop's body, face and gear, or not. It moves them to a render
     * layer that the camera does not draw (the page's own switches of the skins stay as they are),
     * so two screenshots give his drawn pixels on any render path and in any material.
     */
    drawBoop(on) {
      const layer = on ? 0 : 31;
      for (const o of [scene.skinMesh, scene.interiorMesh, scene.phongSkinMesh, scene.faceGroup, view.gearGroup]) {
        o?.traverse?.((c) => c.layers.set(layer));
      }
    },
    /** Test hook: one launch as a drag would send it. */
    launch(pull, angleDeg, hold = false) {
      if (s.intro) skipIntro();
      return fire(pull, angleDeg, hold);
    },
    /** Test hook: the launcher's and Boop's place on the screen (CSS px), and a full pull's drag in CSS px. */
    screenPoints() {
      const lp = view.launchAt || [s.rigX, rigY()];
      const dc = drawnCom();
      const [pw] = pageSize();
      // fullPx: the pouch's (the plate's) whole travel on the screen; dragPx: the drag of a full pull;
      // zoom: the view's width over the play view's
      return {
        launcher: screenOf(lp[0], lp[1] + 0.3),
        boop: screenOf(dc[0], dc[1]),
        fullPx: view.drawM(s.launcher) * (pw / Math.max(1e-6, cam.w)),
        dragPx: fullDragPx(),
        zoom: zoomNow(),
      };
    },
    /** Test hook: the page point (CSS px) of a place on the track, ``d`` m out and ``h`` m up. */
    trackScreen(d, h = 0) {
      return screenOf(s.rigX + Number(d), rigY() + Number(h));
    },
    startSampling() {
      s.samples = [];
      s.sampling = true;
    },
    /**
     * Test hook (proof 3, the recording with sound): record the page's whole sound mix from the
     * sound engine's last node, as WebM/Opus. Returns the start time (Date.now()) or 0.
     */
    startAudioRecording() {
      const last = audio?.synth?.limiter;
      if (!audio?.ctx || !last || typeof MediaRecorder === "undefined" || s.audioRec) return 0;
      const dest = audio.ctx.createMediaStreamDestination();
      last.connect(dest);
      const rec = new MediaRecorder(dest.stream, { mimeType: "audio/webm;codecs=opus" });
      const chunks = [];
      rec.ondataavailable = (e) => {
        if (e.data && e.data.size) chunks.push(e.data);
      };
      rec.start(250);
      s.audioRec = { rec, chunks, dest, last, t0: Date.now() };
      return s.audioRec.t0;
    },
    /** Stops the recording. Resolves to the WebM file as base64, or null. */
    async stopAudioRecording() {
      const r = s.audioRec;
      if (!r) return null;
      await new Promise((done) => {
        r.rec.onstop = done;
        r.rec.stop();
      });
      try {
        r.last.disconnect(r.dest);
      } catch {
        // already apart
      }
      s.audioRec = null;
      const u = new Uint8Array(await new Blob(r.chunks, { type: "audio/webm" }).arrayBuffer());
      let bin = "";
      for (let i = 0; i < u.length; i += 0x8000) bin += String.fromCharCode(...u.subarray(i, i + 0x8000));
      return btoa(bin);
    },
    /** Test hook: the sound engine's one-shot starts [{t, kind}] (t in the audio clock) and the clock now. */
    soundStarts() {
      const log = audio?.synth?.startLog || [];
      return { now: audio?.ctx ? audio.ctx.currentTime : 0, log: log.map((e) => ({ t: e.t, kind: e.kind })) };
    },
    stopSampling() {
      s.sampling = false;
      const out = s.samples;
      s.samples = [];
      return out;
    },
    replayFrame(nowMs) {
      if (!s.on || !replay.active) {
        s.replaySample = null;
        return null;
      }
      const rs = replay.sample(nowMs);
      s.replaySample = rs;
      return rs ? rs.frame : null;
    },
    isReplaying() {
      return Boolean(s.on && replay.active);
    },
    /**
     * Where his eyes go on his track (main.js gives it to the face), in the snapshot's frame, or
     * null. At the sling he looks along the aim, out to where he will go. In flight he looks
     * where he goes. After the run his own mind leads his eyes.
     */
    gazePoint() {
      if (!farOn() || replay.active || s.intro) return null;
      const c = scene._comPos;
      if (!c) return null;
      if (s.phase === "room") {
        const deg = Number((s.aim || s.testAim)?.angleDeg ?? s.restAngle) || 30;
        const a = (deg * Math.PI) / 180;
        return [c[0] + 6 * Math.cos(a), c[1] + 6 * Math.sin(a), c[2] + 1.2];
      }
      if (s.phase === "flight") {
        const sp = Math.hypot(s.vel[0], s.vel[1]);
        if (sp < 3) return null;
        return [c[0] + (4 * s.vel[0]) / sp, c[1] + (4 * s.vel[1]) / sp, c[2] + 1.2];
      }
      return null;
    },
    startReplay,
    stopReplay,
    update,
  };
  window.__squishyRange = api;
  return api;
}
