// An anechoic chamber: the room where antennas are measured. Its foam spikes swallow every echo.
import { CircleGeometry, ConeGeometry, Group, InstancedMesh, Mesh, Object3D, ShaderMaterial, Vector3 } from "three";

import { GROUND } from "./device";
import type { Shared } from "./dome";
import { RAMP } from "./glsl";

const WALL = 3.5;
const HIGH = 2.3;

export class Chamber {
  readonly group = new Group();

  constructor(shared: Shared, small: boolean) {
    const uniforms = { ...shared };
    this.addFoam(uniforms, small ? 0.17 : 0.135);
    this.addPlate(uniforms);
  }

  private addFoam(uniforms: ShaderMaterial["uniforms"], step: number): void {
    const spots: Object3D[] = [];
    const add = (x: number, y: number, z: number, toward?: Vector3) => {
      const spot = new Object3D();
      spot.position.set(x, y, z);
      if (toward) spot.quaternion.setFromUnitVectors(new Vector3(0, 1, 0), toward);
      spot.rotateY(Math.PI / 4);
      spot.scale.set(step * 0.7, toward ? 0.3 : 0.2, step * 0.7);
      spot.updateMatrix();
      spots.push(spot);
    };
    const reach = Math.ceil(WALL / step);
    for (let i = -reach; i <= reach; i++)
      for (let j = -reach; j <= reach; j++) {
        const away = Math.hypot(i, j) * step;
        if (away > 1.02 && away < WALL) add(i * step, GROUND, j * step);
      }
    const wide = step * 1.25;
    const around = Math.round((WALL * Math.PI * 2) / wide);
    for (let row = 0; row * wide < HIGH; row++)
      for (let i = 0; i < around; i++) {
        const angle = (i / around) * Math.PI * 2;
        const [x, z] = [Math.sin(angle), Math.cos(angle)];
        add(x * WALL, GROUND + wide * (row + 0.5), z * WALL, new Vector3(-x, 0, -z));
      }
    // Everything is worked out per corner, because the foam covers the whole screen and has to stay cheap.
    const material = new ShaderMaterial({
      transparent: true,
      uniforms,
      vertexShader: /* glsl */ `
        uniform vec3 hand, aim; uniform float push, time; uniform vec4 pings[3]; uniform float force[3];
        varying vec4 tint;
        ${RAMP}
        void main() {
          float up = position.y;
          mat3 turn = mat3(instanceMatrix);
          vec3 root = instanceMatrix[3].xyz, axis = normalize(turn[1]);
          vec3 p = (instanceMatrix * vec4(position, 1.)).xyz;
          float wall = 1. - abs(axis.y);

          // The foam gives way to the hand, and shakes when a wave runs over the floor.
          vec3 off = root - hand;
          float near = exp(-dot(off, off) * 5.) * push * (1. - wall);
          float wave = 0.;
          for (int i = 0; i < 3; i++) {
            float age = time - pings[i].w, gap = length(root) - .8 - (age - .25) * 2.3;
            wave += force[i] * exp(-gap * gap * 26.) * exp(-age * .9) * step(.2, age);
          }
          p += up * near * (normalize(off + 1e-3) * .13 - axis * .06) + axis * wave * .10 * up;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.);

          vec3 squares = vec3(dot(turn[0], turn[0]), dot(turn[1], turn[1]), dot(turn[2], turn[2]));
          vec3 face = normalize(normalMatrix * (turn * (normal / squares)));
          float light = .30 + .70 * max(dot(face, normalize(vec3(-.55, .55, .62))), 0.);
          vec3 colour = mix(vec3(.050, .085, .40), vec3(.17, .27, .93), light * (.32 + .68 * up));
          // The beam lights the side that it leans to, and the foam that it hits.
          float away = length(p.xz);
          float lean = max(dot(p.xz / away, normalize(aim.xz + 1e-4)), 0.) * (1. - aim.y * .6);
          colour += ramp(.5) * exp(-(away - .9) * 1.5) * (.05 + .34 * lean * lean) * up;
          colour += ramp(.45) * pow(max(dot(normalize(p), aim), 0.), 40.) * up * .55;
          colour += ramp(.62) * (wave + near * .35) * up * .8;
          float front = smoothstep(-.35, .25, dot(normalize(root.xz), normalize(cameraPosition.xz + 1e-4)));
          float fade = mix(smoothstep(${WALL.toFixed(2)}, 1.7, away) * .75 + .25, smoothstep(${(HIGH + GROUND).toFixed(2)}, -.1, p.y) * .34 * (1. - front), wall);
          tint = vec4(colour, fade);
          // The wall next to the camera is not only invisible. It must not hide anything either.
          if (wall > .5 && front > .9) gl_Position = vec4(0., 0., 2., 1.);
        }`,
      fragmentShader: "varying vec4 tint; void main() { gl_FragColor = tint; }",
    });
    const spike = new ConeGeometry(1, 1, 4, 1, true).translate(0, 0.5, 0).toNonIndexed();
    spike.computeVertexNormals();
    const foam = new InstancedMesh(spike, material, spots.length);
    spots.forEach((spot, i) => foam.setMatrixAt(i, spot.matrix));
    foam.frustumCulled = false;
    this.group.add(foam);
  }

  /** The metal floor below the antenna, with the light of the beam on it. */
  private addPlate(uniforms: ShaderMaterial["uniforms"]): void {
    const material = new ShaderMaterial({
      transparent: true,
      uniforms,
      vertexShader: /* glsl */ `
        varying vec2 place;
        void main() { place = vec2(position.x, -position.y); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`,
      fragmentShader: /* glsl */ `
        uniform vec3 aim; uniform float time; uniform vec4 pings[3]; uniform float force[3];
        varying vec2 place;
        ${RAMP}
        void main() {
          float away = length(place);
          float groove = abs(fract(away * 14.) - .5) / fwidth(away * 14.);
          vec3 colour = mix(vec3(.045, .075, .37), vec3(.10, .16, .62), smoothstep(.6, 1., away));
          colour += vec3(.10, .14, .42) * (1. - smoothstep(.4, 1.4, groove)) * .5;
          float lean = max(dot(place / (away + 1e-4), normalize(aim.xz + 1e-4)), 0.);
          colour += ramp(.5) * pow(lean, 3.) * (1. - aim.y * .6) * .30;
          colour *= .35 + .65 * smoothstep(.58, .78, away); // shadow of the base
          gl_FragColor = vec4(colour, 1. - smoothstep(.98, 1.05, away));
        }`,
    });
    const plate = new Mesh(new CircleGeometry(1.06, 96), material);
    plate.rotation.x = -Math.PI / 2;
    plate.position.y = GROUND + 0.001;
    this.group.add(plate);
  }
}
