import { CustomBlending, OneFactor, SrcAlphaFactor, ZeroFactor } from "three";

/** Adds light, and never covers the page behind the canvas. */
export const GLOW = {
  transparent: true,
  depthWrite: false,
  blending: CustomBlending,
  blendSrc: SrcAlphaFactor,
  blendDst: OneFactor,
  blendSrcAlpha: ZeroFactor,
  blendDstAlpha: OneFactor,
} as const;

/** The colours of a gain plot: weak is blue, strong is almost white. */
export const RAMP = /* glsl */ `
vec3 ramp(float x) {
  vec3 c = mix(vec3(.25, .39, 1.), vec3(.60, .36, 1.), smoothstep(.0, .42, x));
  c = mix(c, vec3(1., .40, .42), smoothstep(.36, .70, x));
  c = mix(c, vec3(1., .74, .36), smoothstep(.66, .88, x));
  return mix(c, vec3(1., .96, .84), smoothstep(.88, 1., x));
}`;

/** Moves towards a goal at the same speed on slow and fast screens. Without time it jumps there. */
export const ease = (from: number, to: number, rate: number, seconds: number): number =>
  seconds ? to + (from - to) * Math.exp(-rate * seconds) : to;

export const mix = (a: number, b: number, t: number): number => a + (b - a) * t;

export const smooth = (t: number): number => {
  const x = Math.min(Math.max(t, 0), 1);
  return x * x * (3 - 2 * x);
};
