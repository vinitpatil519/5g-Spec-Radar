// The beam is the real field of the array: every antenna adds its wave in every direction.
import {
  BufferAttribute,
  BufferGeometry,
  DoubleSide,
  Group,
  Mesh,
  Points,
  Quaternion,
  ShaderMaterial,
  Vector3,
} from "three";

import { GLOW, RAMP } from "./glsl";

export const SIDE = 8; // antennas per side
const UP = new Vector3(0, 1, 0);

export class Beam {
  readonly group = new Group();
  private shell: ShaderMaterial;
  private packets: ShaderMaterial;

  /** `gain`: how strongly each antenna sends, from 0 to 1. */
  constructor(private gain: Float32Array, small: boolean) {
    const shared = {
      aim: { value: new Vector3(0, 1, 0) },
      turn: { value: new Quaternion() },
      reach: { value: 1 },
      power: { value: 1 },
      time: { value: 0 },
    };
    this.shell = this.addShell(shared, small ? 112 : 160, small ? 104 : 150);
    this.packets = this.addPackets(shared, small ? 160 : 340);
  }

  private addShell(shared: ShaderMaterial["uniforms"], around: number, out: number): ShaderMaterial {
    const angles = new Float32Array((around + 1) * (out + 1) * 2);
    const faces: number[] = [];
    for (let j = 0, k = 0; j <= out; j++)
      for (let i = 0; i <= around; i++) {
        angles[k++] = i / around;
        angles[k++] = j / out;
        if (i < around && j < out) {
          const a = j * (around + 1) + i;
          faces.push(a, a + around + 1, a + 1, a + 1, a + around + 1, a + around + 2);
        }
      }
    const shape = new BufferGeometry();
    shape.setAttribute("position", new BufferAttribute(new Float32Array((angles.length / 2) * 3), 3));
    shape.setAttribute("uv", new BufferAttribute(angles, 2));
    shape.setIndex(faces);
    const material = new ShaderMaterial({
      ...GLOW,
      side: DoubleSide,
      uniforms: { ...shared, gain: { value: this.gain }, whole: { value: 1 } },
      vertexShader: /* glsl */ `
        uniform vec4 turn; uniform vec3 aim; uniform float reach, whole, gain[${SIDE * SIDE}];
        varying float level, far; varying vec2 angle; varying vec3 seen;
        vec3 rotate(vec3 v) { return v + 2. * cross(turn.xyz, cross(turn.xyz, v) + turn.w * v); }
        // Antennas in a row, half a wavelength apart, all on.
        float row(float a) { float s = sin(a * .5); return abs(s) < 1e-4 ? 1. : sin(${SIDE}. * a * .5) / (${SIDE}. * s); }
        float field(vec2 step) {
          if (whole > .5) return abs(row(step.x) * row(step.y));
          vec2 sum = vec2(0.);
          for (int i = 0; i < ${SIDE * SIDE}; i++) {
            float a = step.x * float(i % ${SIDE}) + step.y * float(i / ${SIDE});
            sum += gain[i] * vec2(cos(a), sin(a));
          }
          return length(sum) / ${SIDE * SIDE}.;
        }
        void main() {
          // The mesh is finest around the beam, where the shape changes fastest.
          float out_ = pow(uv.y, 1.5) * 2.7, around = uv.x * 6.2831853;
          vec3 d = rotate(vec3(sin(out_) * cos(around), cos(out_), sin(out_) * sin(around)));
          float f = field(3.14159265 * (d.xz - aim.xz)) * pow(max(d.y, 0.), .3);
          level = clamp(1. + 20. * log(f + 1e-6) / 2.302585 / 26., 0., 1.);  // 26 dB range
          angle = vec2(uv.x * 36., out_ * 22.);
          far = pow(level, 1.35);
          vec4 p = modelViewMatrix * vec4(d * far * reach, 1.);
          seen = p.xyz;
          gl_Position = projectionMatrix * p;
        }`,
      fragmentShader: /* glsl */ `
        uniform float time, power; varying float level, far; varying vec2 angle; varying vec3 seen;
        ${RAMP}
        void main() {
          if (level < .015) discard;
          vec3 normal = normalize(cross(dFdx(seen), dFdy(seen)));
          float edge = 1. - abs(dot(normal, normalize(seen)));
          vec2 grid = abs(fract(angle - .5) - .5) / fwidth(angle);
          float line = 1. - min(min(grid.x, grid.y), 1.);
          float front = smoothstep(.62, 1., sin(far * 30. - time * 11.));  // wave fronts run outwards
          float alpha = .07 + .52 * pow(edge, 1.8) + .20 * front * level + line * (.07 + .17 * level);
          gl_FragColor = vec4(ramp(level), alpha * smoothstep(0., .25, level) * power);
        }`,
    });
    const mesh = new Mesh(shape, material);
    mesh.frustumCulled = false;
    this.group.add(mesh);
    return material;
  }

  /** Small parts of the signal that fly along the beam. */
  private addPackets(shared: ShaderMaterial["uniforms"], count: number): ShaderMaterial {
    const seeds = new Float32Array(count * 4).map(() => Math.random());
    const shape = new BufferGeometry();
    shape.setAttribute("position", new BufferAttribute(new Float32Array(count * 3), 3));
    shape.setAttribute("seed", new BufferAttribute(seeds, 4));
    const material = new ShaderMaterial({
      ...GLOW,
      uniforms: { ...shared, scale: { value: 1 } },
      vertexShader: /* glsl */ `
        attribute vec4 seed; uniform vec4 turn; uniform float time, reach, scale; varying float way;
        vec3 rotate(vec3 v) { return v + 2. * cross(turn.xyz, cross(turn.xyz, v) + turn.w * v); }
        void main() {
          way = fract(seed.x + time * (.35 + .4 * seed.y));
          float off = .13 * sqrt(-log(max(seed.z, 1e-3))) , around = seed.w * 6.2831853 + way * 2.;
          vec4 p = modelViewMatrix * vec4(rotate(vec3(sin(off) * cos(around), cos(off), sin(off) * sin(around))) * way * reach, 1.);
          gl_PointSize = scale * (.5 + seed.y) * (1. - way * .55) / -p.z;
          gl_Position = projectionMatrix * p;
        }`,
      fragmentShader: /* glsl */ `
        uniform float power; varying float way;
        ${RAMP}
        void main() {
          float r = length(gl_PointCoord - .5) * 2.;
          gl_FragColor = vec4(ramp(.55 + way * .45), (1. - smoothstep(.1, 1., r)) * smoothstep(0., .12, way) * (1. - smoothstep(.9, 1., way)) * power);
        }`,
    });
    const points = new Points(shape, material);
    points.frustumCulled = false;
    this.group.add(points);
    return material;
  }

  /** `aim` as the array sees it: straight up is the middle of its face. */
  update(aim: Vector3, reach: number, power: number, time: number, scale: number): void {
    const all = this.shell.uniforms;
    (all.aim!.value as Vector3).copy(aim);
    (all.turn!.value as Quaternion).setFromUnitVectors(UP, aim);
    all.reach!.value = reach;
    all.power!.value = power;
    all.time!.value = time;
    all.whole!.value = this.gain.every((g) => g > 0.999) ? 1 : 0;
    this.packets.uniforms.scale!.value = 22 * scale;
  }
}
