/**
 * Crisp inline SVG icon library for tools and HUD buttons.
 * Inline SVGs have empty textContent (preserving accessible/scripted text matching)
 * and scale cleanly across Retina iPhones, Android, and desktop monitors.
 */

const ICON_PATHS = Object.freeze({
  hand: '<path d="M9 11V4.5a1 1 0 0 1 2 0V9m0-3.5a1 1 0 0 1 2 0V9m0-2a1 1 0 0 1 2 0v4.5a5 5 0 0 1-5 5H8.5a4.5 4.5 0 0 1-3.8-2.1L2.7 10.7a1 1 0 0 1 1.6-1.2L6 11.2V5.5a1 1 0 0 1 2 0V11"/>',
  poke: '<path d="M2.5 7.5h3.5M2 10.5h3M3 13.5h2.5"/><path d="M8.5 6.5a1.3 1.3 0 0 1 2.6 0v2.8h.9a1.2 1.2 0 0 1 2.4 0v.5a1.2 1.2 0 0 1 2.1.8v1.6a4.3 4.3 0 0 1-4.3 4.3h-1.2a3.8 3.8 0 0 1-3.4-2.1L6.4 11.7a1.1 1.1 0 0 1 1.7-1.3l.4.5V6.5z"/>',
  pin: '<path d="M12.5 3.5l4 4-2 2-1.5-.5-3.5 3.5 1 2.5-1.5 1.5-3.5-3.5-3 3-.8-.8 3-3-3.5-3.5 1.5-1.5 2.5 1L11 5.5l-.5-1.5 2-2z"/>',
  ball: '<circle cx="10" cy="10" r="7"/><path d="M6.4 6.6a4.8 4.8 0 0 1 5.4-1.2M4.4 11.4c3.4 1.8 7.8 1.8 11.2 0"/>',
  crate: '<rect x="3.5" y="3.5" width="13" height="13" rx="2"/><path d="M3.5 10h13M10 3.5v13M4.2 4.2l11.6 11.6"/>',
  bowling: '<circle cx="10" cy="10" r="7"/><circle cx="8.2" cy="7.2" r="1" fill="currentColor" stroke="none"/><circle cx="11.2" cy="7.2" r="1" fill="currentColor" stroke="none"/><circle cx="9.7" cy="9.8" r="1" fill="currentColor" stroke="none"/>',
  bat: '<path d="M15.8 3.2c1 1 .8 2.6-.3 3.7L8.2 14.2l-2.4-2.4 7.3-7.3c1.1-1.1 2.7-1.3 3.7-.3zM5.8 11.8L3.2 15.8l1 1 4-2.6"/>',
  gravity_flip: '<path d="M10 16V4m0 0L6 8m4-4l4 4M4 16h12"/>',
  zero_g: '<circle cx="10" cy="10" r="4"/><ellipse cx="10" cy="10" rx="8" ry="3" transform="rotate(-24 10 10)"/>',
  slow_motion: '<circle cx="10" cy="11" r="6"/><path d="M10 8v3.2l2.2 1.4M8 3h4M10 3v2"/>',
  fan: '<path d="M2.5 6.5h8.5a2 2 0 1 0-1.6-3.2M2.5 10h12a2.2 2.2 0 1 1-1.8 3.5M2.5 13.5h6.5a1.8 1.8 0 1 1-1.4 2.9"/>',
  vortex: '<path d="M10 10a1.6 1.6 0 1 1 1.4-2.4 3.4 3.4 0 1 1-4.8 3.6 5.5 5.5 0 1 1 8.4 4.2"/><path d="M14.5 13.5l2.5 1-1 2.4"/>',
  freeze: '<path d="M10 2.2v15.6M3.2 6.1l13.6 7.8M16.8 6.1L3.2 13.9"/><path d="M8.3 4.2L10 5.8l1.7-1.6M8.3 15.8L10 14.2l1.7 1.6M4.3 8.5l1.9-.6-.6-1.9M15.7 11.5l-1.9.6.6 1.9"/>',
  soften: '<path d="M10 2.8C10 2.8 4.6 8.8 4.6 12.4a5.4 5.4 0 1 0 10.8 0C15.4 8.8 10 2.8 10 2.8z"/><path d="M7.6 12.8c.2 1.4 1.3 2.4 2.7 2.5"/>',
  sticky: '<path d="M3.5 16h13M5.5 16V9.2a2 2 0 1 1 4 0v2.4a1.5 1.5 0 1 0 3 0V7a1.5 1.5 0 0 1 3 0v9"/><circle cx="7.5" cy="5.2" r="1.1" fill="currentColor" stroke="none"/>',
  blade: '<path d="M16 4L5.5 14.5M16 4l-2 5.5-5 5-3.5 1.5 1.5-3.5 5-5L16 4z"/>',
  shockwave: '<circle cx="10" cy="10" r="2.4" fill="currentColor" stroke="none"/><circle cx="10" cy="10" r="5.4" stroke-dasharray="3 2"/><circle cx="10" cy="10" r="8.2" stroke-dasharray="4 3"/>',
  heal: '<path d="M10 4v12M4 10h12" stroke-width="2.5"/><rect x="3" y="3" width="14" height="14" rx="4"/>',
  second_body: '<circle cx="7.5" cy="7" r="2.6"/><path d="M3.5 15.5a4 4 0 0 1 8 0"/><circle cx="13.5" cy="7.5" r="2.2"/><path d="M12.2 15.5h4.3a3.2 3.2 0 0 0-3-3.5"/>',
  lock: '<rect x="5" y="9" width="10" height="7.5" rx="1.8"/><path d="M7.2 9V6.8a2.8 2.8 0 0 1 5.6 0V9"/>',
  sound_on: '<path d="M4 8.2h2.8L11 4.8v10.4L6.8 11.8H4z"/><path d="M13.6 7.4a3.8 3.8 0 0 1 0 5.2M15.8 5.2a6.8 6.8 0 0 1 0 9.6"/>',
  sound_off: '<path d="M4 8.2h2.8L11 4.8v10.4L6.8 11.8H4z"/><path d="M13.5 8l4 4m0-4l-4 4"/>',
  reset: '<path d="M4.2 10a5.8 5.8 0 1 0 1.7-4.1L4 7.8M4 4v3.8h3.8"/>',
  settings: '<circle cx="10" cy="10" r="2.6"/><path d="M10 3.2v1.6m0 10.4v1.6M3.2 10h1.6m10.4 0h1.6M5.2 5.2l1.1 1.1m7.4 7.4l1.1 1.1M14.8 5.2l-1.1 1.1m-7.4 7.4l-1.1 1.1"/>',
  shop: '<path d="M4 7h12l-1 9.5H5L4 7zM7.2 7V5.6a2.8 2.8 0 0 1 5.6 0V7"/>',
  zoom_in: '<circle cx="9" cy="9" r="5.5"/><path d="M13.2 13.2L17 17M9 6.5v5M6.5 9h5"/>',
  zoom_out: '<circle cx="9" cy="9" r="5.5"/><path d="M13.2 13.2L17 17M6.5 9h5"/>',
  cam_fit: '<path d="M4 8V4h4M16 8V4h-4M4 12v4h4M16 12v4h-4"/><circle cx="10" cy="10" r="1.8" fill="currentColor" stroke="none"/>',
  // The room builder (client/src/room_build.js)
  build: '<path d="M11.5 3.5l5 5-2 2-5-5z"/><path d="M10.5 6.5l-7 7a1.4 1.4 0 0 0 2 2l7-7"/>',
  plank: '<rect x="2.5" y="8" width="15" height="4" rx="1"/><path d="M6 8v4M14 8v4"/>',
  peg: '<circle cx="10" cy="10" r="3"/><circle cx="10" cy="10" r="0.9" fill="currentColor" stroke="none"/><path d="M10 3v2M10 15v2"/>',
  spikes: '<path d="M2.5 13h15M3.5 13l1.5-5 1.5 5M8.5 13l1.5-5 1.5 5M13.5 13l1.5-5 1.5 5"/>',
  pad: '<path d="M3 13.5h14M4.5 13.5c0-3 11-3 11 0"/><path d="M10 9V4m0 0L8 6m2-2l2 2"/>',
  fan_piece: '<rect x="3" y="12" width="14" height="4" rx="1"/><path d="M6 10V5M10 10V3.5M14 10V5"/>',
  done: '<path d="M4 10.5l4 4 8-9"/>',
  clear: '<path d="M4.5 6h11M8 6V4.5h4V6M6 6l.8 10h6.4L14 6"/>',
  wide: '<path d="M2.5 10h15M2.5 10l3-3M2.5 10l3 3M17.5 10l-3-3M17.5 10l-3 3"/>',
  tall: '<path d="M10 2.5v15M10 2.5l-3 3M10 2.5l3 3M10 17.5l-3-3M10 17.5l3-3"/>',
});

/**
 * Create a lightweight inline SVG element for the given icon name.
 * @param {string} name
 * @param {string} [className="tool-icon"]
 * @returns {SVGSVGElement}
 */
export function createIconSvg(name, className = "tool-icon") {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("width", "16");
  svg.setAttribute("height", "16");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", className);
  svg.innerHTML = ICON_PATHS[name] || ICON_PATHS.hand;
  return svg;
}
