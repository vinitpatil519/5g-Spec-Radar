// A radome: the dome of panels that protects a radar. Every light on it is one real mistake.
import {
  BufferAttribute,
  BufferGeometry,
  DoubleSide,
  Group,
  IcosahedronGeometry,
  type IUniform,
  Mesh,
  MeshStandardMaterial,
  Points,
  ShaderMaterial,
  TorusGeometry,
  Vector3,
  type Vector4,
} from "three";

import { mistakes } from "../facts";
import { GROUND } from "./device";
import { GLOW, RAMP } from "./glsl";

const RIM = 1.3; // the oldest mistakes sit 74 degrees from the top
const TOP = 0.2;

/** What every part of the scene reacts to. */
export interface Shared {
  [name: string]: IUniform;
  time: IUniform<number>;
  born: IUniform<number>; // seconds since the first picture
  aim: IUniform<Vector3>; // where the beam points, from the middle of the dome
  touch: IUniform<Vector3>; // the place on the dome under the pointer
  hand: IUniform<Vector3>; // the place on the floor under the pointer
  push: IUniform<number>; // how strongly the pointer presses, from 0 to 1
  pings: IUniform<Vector4[]>; // direction and start of the last waves
  force: IUniform<number[]>;
}

/** Panels rise under the pointer and when a wave passes. The lights on them move along. */
const LIFT = /* glsl */ `
uniform vec3 touch; uniform float push, time, born; uniform vec4 pings[3]; uniform float force[3];
float arrive(vec3 d) { return smoothstep(0., 1., born * 1.15 - (d.y + .42) * .75); }
float lift(vec3 d) {
  float off = acos(clamp(dot(d, touch), -1., 1.));
  float sum = push * .075 * exp(-off * off * 13.) + (1. - arrive(d)) * .55;
  for (int i = 0; i < 3; i++) {
    float age = time - pings[i].w, gap = acos(clamp(dot(d, pings[i].xyz), -1., 1.)) - age * 2.1;
    sum += force[i] * .06 * exp(-gap * gap * 55.) * exp(-age * 1.5);
  }
  return sum;
}`;

/** Around: the place of the rule in the document. Up: newer mistakes are closer to the top. */
function directions(): Vector3[] {
  const order = mistakes.map((_, i) => i).sort((a, b) =>
    mistakes[a]!.clause.localeCompare(mistakes[b]!.clause, "en", { numeric: true }),
  );
  const days = mistakes.map((m) => Date.parse(m.seen));
  const first = Math.min(...days);
  const span = Math.max(...days) - first;
  const places: Vector3[] = [];
  order.forEach((index, rank) => {
    const around = (rank / order.length) * Math.PI * 2;
    const down = RIM + ((days[index]! - first) / span) * (TOP - RIM);
    places[index] = new Vector3().setFromSphericalCoords(1, down, around);
  });
  return places;
}

export class Dome {
  readonly group = new Group();
  readonly places = directions();
  private lights: ShaderMaterial;

  constructor(private shared: Shared) {
    this.addPanels();
    this.lights = this.addLights();
    const ring = new Mesh(new TorusGeometry(Math.sqrt(1 - GROUND ** 2), 0.016, 12, 128), new MeshStandardMaterial({ color: 0xb4c1ff, metalness: 1, roughness: 0.3 }));
    ring.rotation.x = Math.PI / 2;
    ring.position.y = GROUND + 0.012;
    this.group.add(ring);
  }

  private addPanels(): void {
    const ball = new IcosahedronGeometry(1, 4).getAttribute("position");
    const corners: number[] = [];
    const middles: number[] = [];
    const weights: number[] = [];
    const [a, b, c, middle] = [new Vector3(), new Vector3(), new Vector3(), new Vector3()];
    for (let i = 0; i < ball.count; i += 3) {
      [a, b, c].forEach((corner, k) => corner.fromBufferAttribute(ball, i + k));
      if (Math.max(a.y, b.y, c.y) < GROUND) continue;
      middle.copy(a).add(b).add(c).normalize();
      [a, b, c].forEach((corner, k) => {
        corners.push(corner.x, corner.y, corner.z);
        middles.push(middle.x, middle.y, middle.z);
        weights.push(Number(k === 0), Number(k === 1), Number(k === 2));
      });
    }
    const shape = new BufferGeometry();
    shape.setAttribute("position", new BufferAttribute(new Float32Array(corners), 3));
    shape.setAttribute("middle", new BufferAttribute(new Float32Array(middles), 3));
    shape.setAttribute("weight", new BufferAttribute(new Float32Array(weights), 3));
    const material = new ShaderMaterial({
      ...GLOW,
      side: DoubleSide,
      uniforms: this.shared,
      vertexShader: /* glsl */ `
        attribute vec3 middle, weight; uniform vec3 aim;
        varying vec3 seen, corner; varying float high, hit, raised, there;
        ${LIFT}
        void main() {
          raised = lift(middle); there = arrive(middle);
          float off = acos(clamp(dot(middle, aim), -1., 1.));
          hit = exp(-off * off * 22.);
          corner = weight;
          vec3 p = mix(position, middle, .035) + middle * raised;
          high = p.y;
          vec4 v = modelViewMatrix * vec4(p, 1.);
          seen = v.xyz;
          gl_Position = projectionMatrix * v;
        }`,
      fragmentShader: /* glsl */ `
        varying vec3 seen, corner; varying float high, hit, raised, there;
        ${RAMP}
        void main() {
          if (high < ${GROUND.toFixed(2)}) discard;
          vec3 normal = normalize(cross(dFdx(seen), dFdy(seen))), eye = normalize(-seen);
          normal *= sign(dot(normal, eye));
          vec3 w = corner / fwidth(corner);
          float strut = 1. - smoothstep(.4, 1.6, min(min(w.x, w.y), w.z));
          float rim = pow(1. - dot(normal, eye), 3.);
          // Two lamps of the room, mirrored in the glass. Every panel catches them at another angle.
          vec3 back = reflect(-eye, normal);
          float shine = pow(max(dot(back, normalize(vec3(-.45, .75, .5))), 0.), 26.) + .6 * pow(max(dot(back, normalize(vec3(.8, .35, .2))), 0.), 34.);
          shine *= smoothstep(-.1, .4, high); // no loose reflections next to the floor
          vec3 glass = vec3(.56, .64, 1.) * (.018 + .20 * rim + .22 * shine + .15 * strut);
          float warm = clamp(hit + raised * 7., 0., 1.);
          glass += ramp(.18 + .55 * warm) * warm * (.16 + .5 * strut);
          gl_FragColor = vec4(glass, 1.) * there;
        }`,
    });
    const panels = new Mesh(shape, material);
    panels.frustumCulled = false;
    this.group.add(panels);
  }

  private addLights(): ShaderMaterial {
    const shape = new BufferGeometry().setFromPoints(this.places);
    shape.setAttribute("mended", new BufferAttribute(new Float32Array(mistakes.map((m) => (m.fixed ? 1 : 0))), 1));
    shape.setAttribute("number", new BufferAttribute(new Float32Array(mistakes.map((_, i) => i)), 1));
    const material = new ShaderMaterial({
      transparent: true,
      depthWrite: false,
      uniforms: { ...this.shared, scale: { value: 1 }, chosen: { value: -1 } },
      vertexShader: /* glsl */ `
        attribute float mended, number; uniform float scale, chosen;
        varying float isMended, isChosen, front;
        ${LIFT}
        void main() {
          isMended = mended; isChosen = 1. - step(.5, abs(number - chosen));
          float up = lift(position);
          vec4 p = modelViewMatrix * vec4(position * (1.004 + up), 1.);
          front = smoothstep(-.25, .25, dot(normalize(normalMatrix * position), normalize(-p.xyz)));
          float size = mix(mix(44., 62., front) * (1. + up * 5.), 128. + 8. * sin(time * 6.), isChosen);
          gl_PointSize = scale * size * arrive(position) / -p.z;
          gl_Position = projectionMatrix * p;
        }`,
      fragmentShader: /* glsl */ `
        varying float isMended, isChosen, front;
        void main() {
          vec2 at = (gl_PointCoord - .5) * 2.;
          float r = length(at), soft = fwidth(r) * 1.2;
          vec3 colour = mix(vec3(1., .52, .38), vec3(.50, .96, .80), isMended);
          // A ball for a mistake that is still there, a ring for one that was fixed.
          float edge = mix(.50, .26, isChosen);
          float ball = 1. - smoothstep(edge - soft, edge, r);
          vec3 normal = vec3(at.x, -at.y, sqrt(max(edge * edge - r * r, 0.))) / edge;
          float light = .62 + .5 * max(dot(normal, normalize(vec3(-.5, .7, .6))), 0.);
          float spark = pow(max(dot(normal, normalize(vec3(-.4, .62, .68))), 0.), 24.);
          float tube = abs(r - .47) / .11;
          float ring = 1. - smoothstep(1. - soft * 8., 1., tube);
          float ringLight = .72 + .4 * (1. - tube) * (.6 - .5 * at.y);
          float alpha = mix(ball, max(ring, ball * isChosen), isMended);
          vec3 lit = colour * mix(light, mix(ringLight, light, isChosen), isMended) + spark * .7 * mix(1., isChosen, isMended);
          // Target marks around the chosen one.
          float mark = isChosen * smoothstep(.80 - soft, .80, r) * (1. - smoothstep(.90, .90 + soft, r)) * step(.32, abs(abs(at.x) - abs(at.y)));
          float halo = exp(-r * r * 5.) * .30 * (1. - isMended * .5);
          lit = mix(lit, vec3(1.), mark);
          alpha = max(max(alpha, mark), halo) * mix(.55, 1., max(front, isChosen));
          if (alpha < .01) discard;
          gl_FragColor = vec4(lit, alpha);
        }`,
    });
    const lights = new Points(shape, material);
    lights.frustumCulled = false;
    lights.renderOrder = 3;
    this.group.add(lights);
    return material;
  }

  update(chosen: number, scale: number): void {
    this.lights.uniforms.chosen!.value = chosen;
    this.lights.uniforms.scale!.value = scale;
  }
}
