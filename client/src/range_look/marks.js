/**
 * The Range's look: the guide marks. The aim arrow, the ghost of the last pull, the "Back to Boop"
 * control and the sign of the next goal at the frame's edge are one family: chalk on ink (palette
 * MARKS), warm as the grade's light. They stay the lightest and the darkest things in the frame,
 * so the arrow is unmistakable on each stage. The goal's sign has the goal's own signal paint.
 *
 * The view owns the marks (client/src/range_view.js builds and moves them, client/src/range_mode.js
 * owns the control). This module changes only their colour and their surface.
 */

import { LOOK_NOISE_GLSL } from "./materials.js";
import { MARKS, MATERIALS } from "./palette.js";

const hex = (v) => `#${v.toString(16).padStart(6, "0")}`;

/** A flat mark (MeshBasicMaterial) with the hand of a chalk stroke: a slow, small change of value. */
function chalk(mat) {
  mat.customProgramCacheKey = () => "range_look_chalk";
  mat.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec2 vLookMk;")
      .replace("#include <project_vertex>", "#include <project_vertex>\nvLookMk = (modelMatrix * vec4(transformed, 1.0)).xy;");
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>\nvarying vec2 vLookMk;\n${LOOK_NOISE_GLSL}`)
      .replace("#include <map_fragment>", "#include <map_fragment>\ndiffuseColor.rgb *= 0.94 + 0.08 * lookNoise(vec3(vLookMk * 6.0, 1.0));");
  };
  mat.needsUpdate = true;
}

/** A ghost dot keeps the colour that the view gives it (its meaning), drawn as chalk of that colour. */
function chalkTint(mat) {
  mat.customProgramCacheKey = () => "range_look_chalk_tint";
  mat.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace(
      "#include <map_fragment>",
      "#include <map_fragment>\ndiffuseColor.rgb = mix(diffuseColor.rgb, vec3(1.0, 0.905, 0.716), 0.42);"
    );
  };
  mat.needsUpdate = true;
}

/** The control that brings the view back to Boop: the arrow's own chalk and ink. */
function styleControl() {
  if (typeof document === "undefined" || document.getElementById("look-marks-style")) return;
  const ink = hex(MARKS.ink);
  const st = document.createElement("style");
  st.id = "look-marks-style";
  st.textContent = `
#btn-range-home { background: ${hex(MARKS.chalk)}; color: ${ink}; border: 1.5px solid ${ink}; box-shadow: 0 2px 0 ${ink}55; font-weight: 700; }
#btn-range-home:hover { background: #fffaf0; }
#btn-range-home kbd { background: ${ink}; color: ${hex(MARKS.chalk)}; border-color: ${ink}; }
.rg-goal.on { opacity: 0.96; }
.rg-goal svg circle:first-child { fill: ${hex(MARKS.chalk)}; stroke: ${ink}; stroke-width: 1.6; }
.rg-goal .rg-goal-chev, .rg-goal .rg-goal-ring { stroke: ${hex(MATERIALS.signal.base)}; }
.rg-card[data-tone="ko"], .rg-card[data-tone="pop"] { transition: opacity 0.7s ease; }
.rg-card[data-tone="ko"] .rg-line, .rg-card[data-tone="pop"] .rg-line { color: ${ink}; font-weight: 500; }
.rg-card.rg-wait { opacity: 0; pointer-events: none; transition: none; }
`;
  document.head.append(st);
}

/** Dress the view's guide marks. */
export function dressMarks(view) {
  const fill = view.aimFill?.material;
  const rim = view.aimRim?.material;
  if (fill) {
    fill.color.setHex(MARKS.chalk);
    chalk(fill);
  }
  if (rim) {
    rim.color.setHex(MARKS.ink);
    rim.opacity = 1;
  }
  for (const d of view.ghost?.userData?.dots || []) {
    const m = d.userData?.face?.material;
    if (m) chalkTint(m);
  }
  styleControl();
}
