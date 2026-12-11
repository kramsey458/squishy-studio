/**
 * The Range's interface: its one visual family (2026-12-08). The owner's bar: "AAA graphic quality
 * ... visually pleasing and clean".
 *
 * The family is the family of the guide marks (range_look/marks.js): chalk on ink, warm as the
 * grade's light. The top bar is one calm band of ink. A panel (the run card, the Shop, the stage
 * list, the loadout) is chalk paper with ink text. One colour says "go" or "money" (gold), one says
 * "done" or "worn" (green), one says "hurt" (red). The flight pieces keep their own colours from
 * the play (blue lifts, teal skips, orange bounces).
 *
 * ``UI`` holds the colours once. ``RANGE_CSS`` gives them to the page as CSS variables and styles the
 * bar, the card, the stage list and the loadout panel. The Shop, the aim gauge and the edge tabs
 * keep their CSS in their own files and read the same variables. This file has no import: a node
 * test can read it.
 */

export const UI = Object.freeze({
  ink: "#2b211c", // palette MARKS.ink
  ink2: "#3c3029", // a raised part on the ink
  ink3: "#57463b", // a line or a quiet part on the ink
  inkDeep: "#1f1713", // a well in the ink (the course map)
  chalk: "#fff4dc", // palette MARKS.chalk
  paper: "#fbf1da", // a panel
  paper2: "#f2e4c5", // a part of a panel
  paper3: "#e4d3ae", // a line on a panel that must show
  mute: "#cfbd9d", // quiet text on the ink
  dim: "#78685a", // quiet text on a panel
  gold: "#f6b93b", // go, and money
  gold2: "#c98613",
  go: "#3f9d62", // done, worn
  go2: "#2b7646",
  hurt: "#cf4a2f",
  lift: "#4aa3ea", // a fan
  skip: "#22b3a6", // a bouncer
  bounce: "#f47a1c", // a pad, a kicker
  brick: "#c2583e", // a wall to break
  goalWall: "#e8502c", // a short stage's goal on the map: a wall to break (the goal's signal paint)
  goalMark: "#f2a31b", // a short stage's goal on the map: a bell or a target
});

const FONT = 'ui-rounded,"SF Pro Rounded","Segoe UI Variable Display","Segoe UI",system-ui,-apple-system,sans-serif';

export const TOKENS_CSS = `
:root{--rg-ink:${UI.ink};--rg-ink2:${UI.ink2};--rg-ink3:${UI.ink3};--rg-ink-deep:${UI.inkDeep};--rg-chalk:${UI.chalk};--rg-paper:${UI.paper};
--rg-paper2:${UI.paper2};--rg-paper3:${UI.paper3};--rg-mute:${UI.mute};--rg-dim:${UI.dim};--rg-gold:${UI.gold};--rg-gold2:${UI.gold2};
--rg-go:${UI.go};--rg-go2:${UI.go2};--rg-hurt:${UI.hurt};--rg-lift:${UI.lift};--rg-skip:${UI.skip};--rg-bounce:${UI.bounce};
--rg-line:rgba(43,33,28,0.14);--rg-font:${FONT};
--rg-shadow:0 14px 40px rgba(27,18,12,0.34),0 2px 6px rgba(27,18,12,0.2)}
`;

/** A coin: the mark of money on the bar, on the card and in the Shop. */
const COIN = `content:"";flex:0 0 auto;width:16px;height:16px;border-radius:50%;background:radial-gradient(circle at 36% 32%,#ffe7a3 0 22%,var(--rg-gold) 24% 100%);box-shadow:inset 0 0 0 2px var(--rg-gold2)`;

/**
 * The bar, the card, the stage list and the loadout panel. ``masks``: {sound, mute, gear, help}, each
 * a CSS ``url(...)`` of a line mark (range_look/ui_icons.js glyphMask): the page's own buttons keep
 * their markup, and the Range shows them as marks.
 */
export function rangeCss(masks = {}) {
  return `${TOKENS_CSS}
body.rg-on .ramp-strip,body.rg-on #first-play-guide,body.rg-on #tool-hint-pill,body.rg-on .econ-pops,
body.rg-on #cam-controls,body.rg-on .hud-bottom,body.rg-on .preset-card,body.rg-on #world-state-bar,
body.rg-on #btn-reset,body.rg-on #btn-clear-pins,body.rg-on #btn-sandbox{display:none !important}

/* The page's own bar: on the Range its sound, settings and help buttons are marks at the right end of the one band */
body.rg-on #hud-root{padding-top:0}
body.rg-on .hud-top{height:0;min-height:0;padding:0;margin:0;gap:0}
body.rg-on .hud-top .brand-title,body.rg-on .hud-top .brand-dot,body.rg-on .hud-top .conn-badge[data-state="ready"]{display:none}
body.rg-on .hud-top .brand-card{position:fixed;left:50%;top:62px;transform:translateX(-50%);padding:0}
body.rg-on .hud-top .action-card{position:fixed;top:6px;right:10px;height:40px;box-sizing:border-box;gap:2px;padding:0 0 0 8px;background:none;border:0;
border-left:1px solid rgba(255,244,220,0.16);border-radius:0;box-shadow:none;backdrop-filter:none;-webkit-backdrop-filter:none}
body.rg-on .action-card .audio-slider,body.rg-on .action-card #btn-debug,body.rg-on .action-card #audio-unlock-hint{display:none !important}
body.rg-on .action-card .action-btn{position:relative;width:36px;height:36px;min-width:0;min-height:0;padding:0;border:0;border-radius:10px;background:transparent;
color:var(--rg-chalk);font-size:0;line-height:0;box-shadow:none;overflow:hidden;cursor:pointer;transition:background-color .12s ease}
body.rg-on .action-card .action-btn > *{display:none}
body.rg-on .action-card .action-btn::before{content:"";position:absolute;inset:8px;background:currentColor;
-webkit-mask:var(--rg-mark) center/contain no-repeat;mask:var(--rg-mark) center/contain no-repeat}
body.rg-on .action-card .action-btn:hover{background:var(--rg-ink2)}
body.rg-on .action-card .action-btn:focus-visible,.rg-strip .rg-btn:focus-visible{outline:2px solid var(--rg-gold);outline-offset:1px}
body.rg-on #btn-audio-mute{--rg-mark:${masks.sound || "none"}}
body.rg-on #btn-audio-mute.muted{--rg-mark:${masks.mute || "none"};color:var(--rg-mute)}
body.rg-on #btn-audio-mute.audio-locked{color:var(--rg-gold)}
body.rg-on #btn-settings{--rg-mark:${masks.gear || "none"}}
body.rg-on #btn-help{--rg-mark:${masks.help || "none"}}

/* A control of the family. On a panel: chalk with an ink edge. Gold is the one action to take. */
.rg-btn{pointer-events:auto;display:inline-flex;align-items:center;justify-content:center;gap:7px;box-sizing:border-box;min-height:36px;padding:0 14px;
border-radius:11px;border:1.5px solid rgba(43,33,28,0.24);background:var(--rg-chalk);color:var(--rg-ink);font:700 14px/1.2 var(--rg-font);
cursor:pointer;white-space:nowrap;transition:background-color .12s ease,border-color .12s ease,transform .08s ease}
.rg-btn:hover{background:#fffaf0;border-color:rgba(43,33,28,0.42)}
.rg-btn:active{transform:translateY(1px)}
.rg-btn.primary{background:var(--rg-gold);color:var(--rg-ink);border-color:var(--rg-gold2);box-shadow:0 2px 0 var(--rg-gold2)}
.rg-btn.primary:hover{background:#ffc655}
.rg-btn.on{background:var(--rg-ink);color:var(--rg-chalk);border-color:var(--rg-ink)}
.rg-btn:disabled{opacity:0.45;cursor:default;transform:none}
.rg-btn[hidden]{display:none}
.rg-btn kbd{font:700 10.5px/1 var(--rg-font);padding:3px 5px;border-radius:5px;border:1px solid currentColor;opacity:0.62;letter-spacing:0.02em}
.rg-ic{flex:0 0 auto;width:18px;height:18px;display:block}
.rg-enter{position:fixed;left:12px;z-index:14}

/* The band and the strip on it */
.rg-band{position:fixed;left:0;right:0;top:0;z-index:9;pointer-events:none;background:var(--rg-ink);
border-bottom:1px solid #120c09;box-shadow:0 8px 22px rgba(27,18,12,0.3)}
.rg-strip{position:fixed;left:10px;right:calc(var(--rg-sys-w,124px) + 18px);z-index:14;display:flex;align-items:center;gap:6px;height:40px;
pointer-events:none;font-family:var(--rg-font);color:var(--rg-chalk)}
.rg-strip[hidden],.rg-card[hidden],.rg-drawer[hidden],.rg-fade[hidden],.rg-group[hidden],.rg-band[hidden],
.rg-stage[hidden],.rg-stage span[hidden],.rg-map-wrap[hidden],.rg-dist[hidden],.rg-loadout[hidden],.rg-pay[hidden],.rg-buys[hidden],
.rg-kit[hidden],.rg-kit-row[hidden],#range-money[hidden]{display:none !important}
.rg-strip .rg-btn{min-height:0;height:34px;padding:0 11px;border:0;border-radius:10px;background:transparent;color:var(--rg-chalk);font-size:13.5px;flex-shrink:0}
.rg-strip .rg-btn:hover{background:var(--rg-ink2)}
.rg-strip .rg-btn.on,.rg-strip .rg-btn[aria-expanded="true"]{background:var(--rg-chalk);color:var(--rg-ink)}
/* His track (server/machine.py) is the Range's main place: a gold control in the bar, not in the stage list */
.rg-strip #btn-range-field{background:var(--rg-gold);color:var(--rg-ink);font-weight:800}
.rg-strip #btn-range-field:hover{background:#ffd36e}
.rg-strip #btn-range-field.on{background:var(--rg-chalk);color:var(--rg-ink)}
.rg-strip #btn-range-field[hidden]{display:none}
.rg-stage{pointer-events:none;display:flex;flex-direction:column;justify-content:center;flex:0 1 auto;min-width:0;white-space:nowrap;
margin-left:4px;padding:0 6px 0 12px;border-left:1px solid rgba(255,244,220,0.16);color:var(--rg-chalk)}
.rg-stage b{font:800 14px/1.25 var(--rg-font);overflow:hidden;text-overflow:ellipsis}
.rg-stage span{font:600 12px/1.25 var(--rg-font);color:var(--rg-mute);overflow:hidden;text-overflow:ellipsis}
.rg-group{display:flex;gap:2px;flex-shrink:0;pointer-events:auto;padding:3px;border-radius:12px;background:var(--rg-ink2)}
.rg-strip .rg-group .rg-btn{height:30px;padding:0 10px;border-radius:9px}
.rg-strip .rg-group .rg-btn:hover{background:var(--rg-ink3)}
.rg-strip .rg-group .rg-btn.on{background:var(--rg-chalk);color:var(--rg-ink)}
.rg-swatch{width:15px;height:15px;border-radius:47% 53% 52% 48%/56% 50% 50% 44%;display:inline-block;border:1.5px solid var(--rg-ink);
box-shadow:inset 2px 2px 0 rgba(255,255,255,0.45),inset -2px -2px 0 rgba(43,33,28,0.14)}
.rg-spacer{flex:1 1 0;min-width:0}
/* The way back to Boop: the arrow's own chalk */
.rg-strip #btn-range-home{background:var(--rg-chalk);color:var(--rg-ink);height:32px}
.rg-strip #btn-range-home:hover{background:#fffaf0}
/* The money: one pill on the bar and in the Shop */
.rg-strip .rm-pill,.rg-shop-money{display:inline-flex;align-items:center;gap:7px;flex-shrink:0;height:32px;box-sizing:border-box;padding:0 13px 0 9px;border-radius:999px;
background:var(--rg-ink2);border:1px solid rgba(246,185,59,0.5);color:var(--rg-chalk);font:800 15px/1 var(--rg-font);font-variant-numeric:tabular-nums}
.rg-strip .rm-pill::before,.rg-shop-money::before,.rg-pay b::before{${COIN}}
/* The pay log: its newest line, in the bar beside the money */
.rg-strip .rm-log.rg-log{position:static;flex:0 100 auto;min-width:0;overflow:hidden;width:auto;max-width:250px;z-index:auto;color:var(--rg-mute);font:700 12px/1.2 var(--rg-font)}
.rg-strip .rm-log.rg-log div{text-shadow:none}
.rg-strip .rm-log.rg-log div[data-big]{color:var(--rg-gold)}
.rm-log.rg-log div:nth-child(n+2){display:none}
/* The course map and the distance */
.rg-map-wrap{pointer-events:none;flex:1 1 340px;min-width:110px;max-width:min(41vw,780px);height:40px;box-sizing:border-box;border-radius:10px;overflow:hidden;
background:var(--rg-ink-deep);border:1px solid rgba(255,244,220,0.12)}
.rg-map-cv{display:block;width:100%;height:100%}
.rg-dist{pointer-events:none;display:flex;align-items:baseline;flex-shrink:0;gap:8px;margin-left:4px;padding:0 6px 0 12px;border-left:1px solid rgba(255,244,220,0.16);
color:var(--rg-chalk);font-variant-numeric:tabular-nums;white-space:nowrap}
.rg-dist b{font:800 17px/1.1 var(--rg-font);color:var(--rg-chalk)}
.rg-dist span{font:700 12px/1.1 var(--rg-font);color:var(--rg-mute)}
.rg-dist b{min-width:68px;font-variant-numeric:tabular-nums}
.rg-dist .rg-dist-high{color:var(--rg-lift);font-variant-numeric:tabular-nums}
.rg-dist .rg-dist-high[hidden]{display:none}
.rg-moves{pointer-events:none;display:flex;align-items:center;flex-shrink:0;gap:6px;margin-left:6px}
.rg-moves[hidden]{display:none}
.rg-moves.ready::before{content:"In flight";font:700 11px/1 var(--rg-font);color:var(--rg-mute);margin-right:1px}
.rg-move{font:700 12px/1 var(--rg-font);color:var(--rg-mute);padding:5px 8px;border-radius:9px;border:1px solid rgba(255,244,220,0.16);
  transition:background 0.08s,color 0.08s,border-color 0.08s}
.rg-move kbd{font:800 11px/1 var(--rg-font);color:var(--rg-chalk);background:rgba(255,244,220,0.12);border-radius:5px;padding:2px 5px;margin-right:2px}
.rg-move.on{background:var(--rg-gold);color:var(--rg-ink);border-color:var(--rg-gold)}
.rg-move.on kbd{color:var(--rg-ink);background:rgba(43,33,28,0.16)}
.rg-move.stall{background:#e0704a;border-color:#e0704a;color:#2b211c}
.rg-move.stall kbd{color:#2b211c;background:rgba(43,33,28,0.16)}
/* The booster's chip: a tank that drains (the fuel), a red blink when it is low */
.rg-fuel{display:inline-block;vertical-align:middle;width:34px;height:7px;margin-left:6px;border-radius:4px;background:rgba(255,244,220,0.14);overflow:hidden}
.rg-fuel i{display:block;height:100%;width:100%;background:linear-gradient(90deg,#ff9b3d,#ffd36b);transform-origin:left center}
.rg-move.on .rg-fuel{background:rgba(43,33,28,0.2)}
.rg-move.low .rg-fuel i{background:#e0563a;animation:rg-blink 0.6s steps(2,end) infinite}
.rg-move.empty{opacity:0.5}
@keyframes rg-blink{50%{opacity:0.35}}

/* The loadout panel: what he chooses before a launch and does not need in the bar */
.rg-kit{position:fixed;z-index:21;width:min(452px,calc(100vw - 24px));box-sizing:border-box;padding:14px 14px 10px;border-radius:16px;background:var(--rg-paper);
color:var(--rg-ink);border:1px solid var(--rg-line);box-shadow:var(--rg-shadow);font:600 13px/1.3 var(--rg-font);pointer-events:auto}
.rg-kit h3{margin:0 2px 8px;font:800 12px/1.2 var(--rg-font);letter-spacing:0.08em;text-transform:uppercase;color:var(--rg-dim)}
.rg-kit .rg-loadout{display:flex;flex-direction:column;gap:0}
.rg-kit .rg-lgrp,.rg-kit-row{display:flex;align-items:center;gap:3px;padding:6px 3px;border-radius:12px}
.rg-kit .rg-llbl{flex:0 0 92px;display:flex;align-items:center;gap:8px;font:800 13px/1 var(--rg-font);color:var(--rg-ink);text-transform:none;letter-spacing:0;padding:0}
.rg-kit .rg-lbtn,.rg-kit .rg-group .rg-btn{flex:1 1 0;min-width:0;min-height:0;height:36px;padding:0 4px;border-radius:9px;border:0;background:var(--rg-paper2);color:var(--rg-ink);
font:700 13px/1 var(--rg-font);cursor:pointer;white-space:nowrap;display:inline-flex;align-items:center;justify-content:center;gap:6px;transition:background-color .12s ease}
.rg-kit .rg-lbtn:hover,.rg-kit .rg-group .rg-btn:hover{background:var(--rg-paper3)}
.rg-kit .rg-lbtn.on,.rg-kit .rg-group .rg-btn.on{background:var(--rg-ink);color:var(--rg-chalk)}
.rg-kit .rg-group{flex:1 1 auto;gap:3px;padding:0;background:none;border-radius:0}

/* The run card */
.rg-card{position:fixed;right:16px;top:120px;z-index:20;width:min(340px,calc(100vw - 32px));box-sizing:border-box;padding:22px 18px 16px;border-radius:18px;
background:var(--rg-paper);color:var(--rg-ink);border:1px solid var(--rg-line);box-shadow:var(--rg-shadow);font:500 14px/1.4 var(--rg-font);overflow:hidden auto;overscroll-behavior:contain}
.rg-card::before{content:"";position:absolute;left:0;right:0;top:0;height:6px;background:var(--rg-paper3)}
.rg-card[data-tone="clear"]::before{background:var(--rg-go)}
.rg-card[data-tone="ko"]::before,.rg-card[data-tone="pop"]::before{background:var(--rg-hurt)}
.rg-line{font:800 18px/1.3 var(--rg-font);margin:0 0 12px}
.rg-card[data-tone="clear"] .rg-line{color:var(--rg-go2)}
.rg-pay{display:flex;align-items:center;gap:10px;margin:0 0 10px;padding:9px 12px;border-radius:12px;background:var(--rg-paper2)}
.rg-pay b{display:inline-flex;align-items:center;gap:8px;font:800 22px/1 var(--rg-font);color:var(--rg-ink);font-variant-numeric:tabular-nums}
.rg-pay b::before{width:18px;height:18px}
.rg-pay span{margin-left:auto;color:var(--rg-dim);font:600 13px/1.2 var(--rg-font);font-variant-numeric:tabular-nums}
.rg-buys{display:none}
.rg-actions{display:flex;gap:8px}
/* A card longer than the page scrolls inside: its two actions stay at its foot (range_mode.js maxHeight) */
.rg-card .rg-actions{position:sticky;bottom:0;z-index:2;margin:-8px 0;padding:8px 0;background:var(--rg-paper)}
.rg-actions .rg-btn{flex:1;min-height:46px;font-size:16px;border-radius:13px}
/* The replay: quiet, under the two actions (the picture has its own frame in a replay: post.js) */
.rg-replay-btn{display:flex;width:100%;margin:8px 0 0;min-height:34px;background:transparent;border-color:transparent;color:var(--rg-dim);font-size:13.5px}
.rg-replay-btn:hover{background:var(--rg-paper2);border-color:transparent;color:var(--rg-ink)}

/* The stage list */
.rg-drawer{position:fixed;left:12px;z-index:21;display:flex;flex-direction:column;gap:2px;min-width:236px;padding:8px;border-radius:16px;background:var(--rg-paper);
border:1px solid var(--rg-line);box-shadow:var(--rg-shadow)}
.rg-drawer .rg-btn{justify-content:flex-start;min-height:38px;padding:0 12px;border:0;border-radius:10px;background:transparent;text-align:left}
.rg-drawer .rg-btn:hover{background:var(--rg-paper2)}
.rg-drawer .rg-btn.on{background:var(--rg-ink);color:var(--rg-chalk)}
.rg-drawer-sep{height:1px;background:var(--rg-line);margin:5px 6px}
/* The long stages: a group of their own in the stage list */
.rg-drawer-head{display:flex;flex-wrap:wrap;align-items:center;gap:3px 8px;padding:6px 12px 5px;color:var(--rg-dim)}
.rg-drawer-head b{font:800 11px/1.2 var(--rg-font);letter-spacing:0.09em;text-transform:uppercase;color:var(--rg-ink)}
.rg-drawer-head small{flex:0 0 100%;font:600 12px/1.25 var(--rg-font)}
/* A first-time cue: a gold dot on a button, with one pulse (the Shop's dot says "something is in reach" the same way) */
.rg-cue{flex:0 0 auto;width:8px;height:8px;border-radius:50%;background:var(--rg-gold);box-shadow:0 0 0 2px rgba(246,185,59,0.3);animation:rg-cue 0.9s ease-out 2}
@keyframes rg-cue{0%{box-shadow:0 0 0 0 rgba(246,185,59,0.8)}80%{box-shadow:0 0 0 12px rgba(246,185,59,0)}100%{box-shadow:0 0 0 2px rgba(246,185,59,0.3)}}
@media (prefers-reduced-motion: reduce){.rg-cue{animation:none}}
/* The card's line for the long stages, after the last stage is clear */
.rg-card-note{display:none;margin:0 0 10px;font:600 13px/1.3 var(--rg-font);color:var(--rg-dim)}
.rg-card[data-long="1"] .rg-card-note{display:block}
/* What else is open and not tried yet (range_mode.js alsoOffers): one small button each, in plain words */
.rg-card-also{display:flex;flex-direction:column;gap:5px;margin:0 0 14px}
.rg-card-also[hidden]{display:none}
.rg-also-head{font:700 12px/1.2 var(--rg-font);letter-spacing:0.06em;text-transform:uppercase;color:var(--rg-dim)}
.rg-also{display:flex;flex-direction:column;align-items:flex-start;gap:1px;width:100%;padding:7px 11px;border:1px solid var(--rg-line);border-radius:11px;
background:var(--rg-paper2);color:var(--rg-ink);text-align:left;cursor:pointer}
.rg-also:hover{border-color:var(--rg-gold);background:var(--rg-paper)}
.rg-also b{font:800 14px/1.2 var(--rg-font)}
.rg-also span{font:600 12.5px/1.25 var(--rg-font);color:var(--rg-dim)}

.rg-fade{position:fixed;left:0;top:0;width:100vw;height:100vh;z-index:8;pointer-events:none}
.rg-goal{position:fixed;width:30px;height:30px;z-index:7;pointer-events:none;opacity:0;transition:opacity .25s ease}
.rg-goal.on{opacity:.82}
.rg-goal svg{width:100%;height:100%;display:block;overflow:visible}
@media (prefers-reduced-motion: reduce){.rg-btn{transition:none}}
`;
}
