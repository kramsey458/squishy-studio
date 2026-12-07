/**
 * Crisp inline SVG icon library for tools and HUD buttons.
 * Inline SVGs have empty textContent (preserving accessible/scripted text matching)
 * and scale cleanly across Retina iPhones, Android, and desktop monitors.
 */

const ICON_PATHS = Object.freeze({
  hand: '<path d="M9 11V4.5a1 1 0 0 1 2 0V9m0-3.5a1 1 0 0 1 2 0V9m0-2a1 1 0 0 1 2 0v4.5a5 5 0 0 1-5 5H8.5a4.5 4.5 0 0 1-3.8-2.1L2.7 10.7a1 1 0 0 1 1.6-1.2L6 11.2V5.5a1 1 0 0 1 2 0V11"/>',
  poke: '<path d="M2.5 7.5h3.5M2 10.5h3M3 13.5h2.5"/><path d="M8.5 6.5a1.3 1.3 0 0 1 2.6 0v2.8h.9a1.2 1.2 0 0 1 2.4 0v.5a1.2 1.2 0 0 1 2.1.8v1.6a4.3 4.3 0 0 1-4.3 4.3h-1.2a3.8 3.8 0 0 1-3.4-2.1L6.4 11.7a1.1 1.1 0 0 1 1.7-1.3l.4.5V6.5z"/>',
  pin: '<path d="M12.5 3.5l4 4-2 2-1.5-.5-3.5 3.5 1 2.5-1.5 1.5-3.5-3.5-3 3-.8-.8 3-3-3.5-3.5 1.5-1.5 2.5 1L11 5.5l-.5-1.5 2-2z"/>',
  ball: '<circle cx="10" cy="10" r="7"/><path d="M3.4 8.5c3.5 1.5 9.7 1.5 13.2 0M10 3v14"/>',
  crate: '<rect x="3.5" y="3.5" width="13" height="13" rx="2"/><path d="M3.5 10h13M10 3.5v13M4.2 4.2l11.6 11.6"/>',
  bowling: '<circle cx="10" cy="10" r="7"/><circle cx="8.2" cy="7.2" r="1" fill="currentColor" stroke="none"/><circle cx="11.2" cy="7.2" r="1" fill="currentColor" stroke="none"/><circle cx="9.7" cy="9.8" r="1" fill="currentColor" stroke="none"/>',
  bat: '<path d="M15.8 3.2c1 1 .8 2.6-.3 3.7L8.2 14.2l-2.4-2.4 7.3-7.3c1.1-1.1 2.7-1.3 3.7-.3zM5.8 11.8L3.2 15.8l1 1 4-2.6"/>',
  gravity_flip: '<path d="M10 16V4m0 0L6 8m4-4l4 4M4 16h12"/>',
  zero_g: '<circle cx="10" cy="10" r="4"/><ellipse cx="10" cy="10" rx="8" ry="3" transform="rotate(-24 10 10)"/>',
  slow_motion: '<circle cx="10" cy="11" r="6"/><path d="M10 8v3.2l2.2 1.4M8 3h4M10 3v2"/>',
  fan: '<circle cx="10" cy="10" r="2"/><path d="M10 8C9 4.5 12.5 2.5 14 5c1 1.7-1 3.5-2.5 3.8M12 10c3.5-1 5.5 2.5 3 4-1.7 1-3.5-1-3.8-2.5M10 12c1 3.5-2.5 5.5-4 3-1-1.7 1-3.5 2.5-3.8M8 10C4.5 11 2.5 7.5 5 6c1.7-1 3.5 1 3.8 2.5"/>',
  vortex: '<path d="M10 10a1.6 1.6 0 1 1 1.4-2.4 3.4 3.4 0 1 1-4.8 3.6 5.5 5.5 0 1 1 8.4 4.2"/>',
  freeze: '<path d="M10 2.5v15M2.5 10h15M4.7 4.7l10.6 10.6M15.3 4.7L4.7 15.3"/>',
  soften: '<path d="M10 3C10 3 4.8 9.2 4.8 12.5a5.2 5.2 0 1 0 10.4 0C15.2 9.2 10 3 10 3z"/>',
  sticky: '<path d="M4 15.5h12M6 15.5V9a2 2 0 1 1 4 0v2.5a1.5 1.5 0 1 0 3 0V7a1.5 1.5 0 0 1 3 0v8.5"/>',
  blade: '<path d="M16 4L5.5 14.5M16 4l-2 5.5-5 5-3.5 1.5 1.5-3.5 5-5L16 4z"/>',
  shockwave: '<circle cx="10" cy="10" r="2.2" fill="currentColor" stroke="none"/><path d="M10 2.5v3M10 14.5v3M2.5 10h3M14.5 10h3M4.8 4.8l2.2 2.2M13 13l2.2 2.2M15.2 4.8L13 7M7 13l-2.2 2.2"/>',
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
