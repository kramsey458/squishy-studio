/**
 * The Range's look: the sky. One gradient for a stage, from the horizon's haze colour (the same
 * colour as the fog, so no line shows where the land ends) through a middle tone to the zenith,
 * warmer on the sun's side. The camera has a long lens and never tilts: it sees a band of about
 * 11 degrees over the horizon, so the gradient is made for that band. A fine dither in the frame's
 * grain keeps the gradient free of bands.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_U } from "./materials.js";

export const SKY_GLSL = `
uniform vec3 uZenith;
uniform vec3 uMid;
uniform vec3 uHorizon;
uniform vec3 uGlow;
uniform vec3 uSunCol;
/** The sky at the height e over the horizon (the sine of the elevation), s: 1 toward the sun, -1 away. */
vec3 lookSky(float e, float s) {
  float t = clamp(e, 0.0, 1.0);
  // The view shows 11 degrees of sky, and the far range hides the lowest 6: the gradient is
  // slow, so the sky over the range is still pale and the range has no hard band over it
  vec3 c = mix(uHorizon, uMid, smoothstep(0.0, 0.15, t));
  c = mix(c, uZenith, smoothstep(0.11, 0.42, t));
  float g = pow(clamp(0.5 + 0.5 * s, 0.0, 1.0), 3.0) * (1.0 - smoothstep(0.0, 0.16, t));
  c = mix(c, uGlow, 0.55 * g);
  return c;
}`;

export function skyUniforms(look) {
  return {
    uZenith: { value: new THREE.Color(look.sky.zenith) },
    uMid: { value: new THREE.Color(look.sky.mid) },
    uHorizon: { value: new THREE.Color(look.sky.horizon) },
    uGlow: { value: new THREE.Color(look.sky.glow) },
    uSunCol: { value: new THREE.Color(look.sun.color) },
  };
}

/** The sky dome of the view: it moves with the camera and draws before everything else. */
export class LookSky {
  constructor() {
    this.uniforms = {
      uZenith: { value: new THREE.Color() },
      uMid: { value: new THREE.Color() },
      uHorizon: { value: new THREE.Color() },
      uGlow: { value: new THREE.Color() },
      uSunCol: { value: new THREE.Color() },
      uSunDir: { value: new THREE.Vector3(0, 1, 0) },
      uHaze: { value: new THREE.Color() },
      uLookQuiet: LOOK_U.uLookQuiet,
    };
    this.mesh = new THREE.Mesh(
      new THREE.SphereGeometry(40, 48, 24),
      new THREE.ShaderMaterial({
        side: THREE.BackSide,
        depthWrite: false,
        depthTest: false,
        fog: false,
        uniforms: this.uniforms,
        vertexShader: `varying vec3 vDir; void main() { vDir = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
        fragmentShader: `varying vec3 vDir; uniform vec3 uSunDir; uniform vec3 uHaze; uniform float uLookQuiet;
${SKY_GLSL}
void main() {
  vec3 d = normalize(vDir);
  vec3 c = lookSky(d.y, dot(normalize(d.xz + 1e-5), normalize(uSunDir.xz + 1e-5)));
  // Under the horizon: the haze's colour (the land's far edge fades into it)
  c = mix(c, uHaze, smoothstep(0.004, -0.01, d.y));
  // The sky is the far world's last layer: it gives up the same share of its colour
  c = mix(c, vec3(dot(c, vec3(0.2126, 0.7152, 0.0722))), uLookQuiet);
  gl_FragColor = vec4(c, 1.0);
}`,
      })
    );
    this.mesh.name = "look-sky";
    this.mesh.renderOrder = -1000;
    this.mesh.frustumCulled = false;
    this.mesh.onBeforeRender = (renderer, scene, camera) => {
      this.mesh.position.copy(camera.position);
      this.mesh.updateMatrixWorld();
    };
  }

  setStage(look, sunDir) {
    const u = this.uniforms;
    u.uZenith.value.setHex(look.sky.zenith);
    u.uMid.value.setHex(look.sky.mid);
    u.uHorizon.value.setHex(look.sky.horizon);
    u.uGlow.value.setHex(look.sky.glow);
    u.uSunCol.value.setHex(look.sun.color);
    u.uHaze.value.setHex(look.haze.color);
    u.uSunDir.value.copy(sunDir);
  }
}
