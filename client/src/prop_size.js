/**
 * The size of a thrown prop (docs/PROTOCOL.md section 8.5), set by the player.
 *
 * A small control sits next to the active prop tool (Ball, Crate, Bowling ball) in the
 * tool bar: a small ball at the left, a big ball at the right, and a slider between
 * them on a log scale (a marble to a boulder). The keys [ and ] step it. The prop in the
 * player's hand while they aim has this size, so the size shows before the throw. The
 * page keeps the size of each prop (localStorage). No number shows in the play space.
 */
import { dialToPropSize, isPropTool, propSizeLimits, propSizeToDial } from "./controls_logic.js";

const DIAL_STEPS = 1000;

const CSS = `
.tool-bar .prop-size { display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0;
  padding: 0 8px 0 4px; height: 34px; border-radius: 10px; background: rgba(255, 255, 255, 0.7);
  border: 1px solid rgba(24, 34, 52, 0.14); margin-left: 2px; }
.tool-bar .prop-size .ps-dot { display: inline-block; border-radius: 50%; background: #2563eb; flex-shrink: 0; }
.tool-bar .prop-size .ps-small { width: 6px; height: 6px; }
.tool-bar .prop-size .ps-big { width: 16px; height: 16px; }
.tool-bar .prop-size input[type="range"] { width: 92px; margin: 0; accent-color: #2563eb; cursor: pointer; }
`;

/**
 * @param {{hud:any, input:any, state:any}} deps
 */
export function mountPropSize({ hud, input, state }) {
  if (typeof document !== "undefined") {
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  const limitsOf = (toolId) => propSizeLimits(toolId, state.hello?.charged_throw || null);

  function addControl(bar) {
    const toolId = hud.activeToolId;
    if (!isPropTool(toolId)) return;
    const btn = bar.querySelector(`.tool-btn[data-tool-id="${toolId}"]`);
    if (!btn) return;
    const lim = limitsOf(toolId);
    const wrap = document.createElement("span");
    wrap.className = "prop-size";
    wrap.title = "Size of the prop: drag, or press [ and ]";
    const small = document.createElement("span");
    small.className = "ps-dot ps-small";
    const big = document.createElement("span");
    big.className = "ps-dot ps-big";
    const range = document.createElement("input");
    range.type = "range";
    range.min = "0";
    range.max = String(DIAL_STEPS);
    range.step = "1";
    range.setAttribute("aria-label", "Size of the prop");
    range.dataset.toolId = String(toolId);
    range.value = String(Math.round(propSizeToDial(input.propSize(toolId), lim) * DIAL_STEPS));
    range.addEventListener("pointerdown", () => {
      dragging = true;
    });
    range.addEventListener("input", () => {
      input.setPropSize(toolId, dialToPropSize(Number(range.value) / DIAL_STEPS, limitsOf(toolId)));
    });
    // Keys stay with the play (the slider does not keep the focus after a drag)
    range.addEventListener("change", () => range.blur());
    wrap.append(small, range, big);
    btn.after(wrap);
  }

  // A SCENE message renders the tool bar again. A new slider in the middle of a drag ends
  // the drag, so while the player holds the slider the render waits until they let go.
  let dragging = false;
  let renderWaits = false;
  const prevOverride = hud.toolBarOverride;
  hud.toolBarOverride = (bar) => {
    if (prevOverride && prevOverride(bar)) return true;
    if (dragging && bar.querySelector(".prop-size input")) {
      renderWaits = true;
      return true;
    }
    return false;
  };
  if (typeof window !== "undefined") {
    const endDrag = () => {
      if (!dragging) return;
      dragging = false;
      if (renderWaits) {
        renderWaits = false;
        hud._renderTools?.();
      }
    };
    window.addEventListener("pointerup", endDrag, true);
    window.addEventListener("pointercancel", endDrag, true);
  }

  const prev = hud.onToolBarRendered;
  hud.onToolBarRendered = (bar) => {
    prev?.(bar);
    addControl(bar);
  };

  input.onPropSizeChange = (toolId, size) => {
    const range = hud.toolBar?.querySelector?.(`.prop-size input[data-tool-id="${toolId}"]`);
    if (range && document.activeElement !== range) {
      range.value = String(Math.round(propSizeToDial(size, limitsOf(toolId)) * DIAL_STEPS));
    }
  };

  return {
    /** The control of the active prop tool, for tests. */
    getState() {
      const toolId = hud.activeToolId;
      return { toolId, size: input.propSize(toolId), limits: isPropTool(toolId) ? limitsOf(toolId) : null };
    },
  };
}
