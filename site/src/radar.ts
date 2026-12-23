// The figure on the first screen: an 8 x 8 phased array whose beam points at real mistakes.
import {
  AdditiveBlending,
  BufferAttribute,
  BufferGeometry,
  BoxGeometry,
  Color,
  ColorManagement,
  ConeGeometry,
  DoubleSide,
  Group,
  InstancedMesh,
  LinearSRGBColorSpace,
  LineBasicMaterial,
  LineSegments,
  Mesh,
  MeshBasicMaterial,
  Object3D,
  PerspectiveCamera,
  Points,
  Quaternion,
  Scene,
  ShaderMaterial,
  Vector2,
  Vector3,
  WebGLRenderer,
} from "three";

import { calm, mistakes } from "./facts";

const ELEMENTS = 8; // per side
const RIM = 1.17; // the oldest mistakes sit 67 degrees from the top
const TOP = 0.2;
const UP = new Vector3(0, 1, 0);

// The colours of a gain plot: weak is blue, strong is almost white.
const RAMP = /* glsl */ `
vec3 ramp(float x) {
  vec3 c = mix(vec3(.25, .39, 1.), vec3(.60, .36, 1.), smoothstep(.0, .42, x));
  c = mix(c, vec3(1., .40, .42), smoothstep(.36, .70, x));
  c = mix(c, vec3(1., .74, .36), smoothstep(.66, .88, x));
  return mix(c, vec3(1., .96, .84), smoothstep(.88, 1., x));
}`;

export interface Aim {
  index: number;
  x: number; // on the screen, in pixels
  y: number;
  locked: boolean;
}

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

export class Radar {
  private renderer: WebGLRenderer;
  private scene = new Scene();
  private camera = new PerspectiveCamera(30, 1, 0.1, 30);
  private world = new Group();
  private places = directions();
  private beam: ShaderMaterial;
  private dots: ShaderMaterial;
  private floor: ShaderMaterial;
  private panel: InstancedMesh;
  private screen: Vector2[] = this.places.map(() => new Vector2());
  private pointer = new Vector2(0, 0);
  private touched = -1e9; // when the visitor last moved the beam
  private hopped = performance.now() + 3500; // the first one stays a little longer
  // Misspelled names are the easiest ones to understand, so the tour shows only those.
  private tour = mistakes.flatMap((m, i) => (m.fix && m.why.startsWith("misspelled") ? [i] : []));
  private stop_ = Math.max(0, this.tour.findIndex((i) => mistakes[i]!.name === "VarMeasRelectionConfig"));
  private target = 0;
  private aim = new Vector3(0.25, 1, 0.2).normalize();
  private locked = -1;
  private size = new Vector2(1, 1);
  private running = false;
  private last = 0;
  private clock = 0;
  dive = 0; // 0: beside the dome. 1: straight above it, like a radar screen.
  onAim: (aim: Aim) => void = () => {};

  constructor(private canvas: HTMLCanvasElement) {
    ColorManagement.enabled = false; // the colours below are written as they should look
    this.renderer = new WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    this.renderer.outputColorSpace = LinearSRGBColorSpace;
    this.scene.add(this.world);
    this.floor = this.addFloor();
    this.addDome();
    this.panel = this.addPanel();
    this.beam = this.addBeam();
    this.dots = this.addDots();
    this.target = this.tour[this.stop_] ?? 0;
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
  }

  private addBeam(): ShaderMaterial {
    const around = 160;
    const out = 150;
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
      transparent: true,
      depthWrite: false,
      side: DoubleSide,
      blending: AdditiveBlending,
      uniforms: { turn: { value: new Quaternion() }, aim: { value: this.aim }, time: { value: 0 }, power: { value: 1 } },
      vertexShader: /* glsl */ `
        uniform vec4 turn; uniform vec3 aim; uniform float power;
        varying float level; varying vec2 angle;
        vec3 rotate(vec3 v) { return v + 2. * cross(turn.xyz, cross(turn.xyz, v) + turn.w * v); }
        // Field of ${ELEMENTS} antennas in a row, half a wavelength apart.
        float row(float x) {
          float a = 1.5707963 * x, s = sin(a);
          return abs(s) < 1e-4 ? 1. : sin(${ELEMENTS}. * a) / (${ELEMENTS}. * s);
        }
        void main() {
          // The mesh is finest around the beam, where the shape changes fastest.
          float out_ = pow(uv.y, 1.5) * 2.7, around = uv.x * 6.2831853;
          vec3 d = rotate(vec3(sin(out_) * cos(around), cos(out_), sin(out_) * sin(around)));
          float field = abs(row(d.x - aim.x) * row(d.z - aim.z)) * pow(max(d.y, 0.), .3);
          level = clamp(1. + 20. * log(field + 1e-6) / 2.302585 / 26., 0., 1.);  // 26 dB range
          angle = vec2(uv.x * 36., out_ * 22.);
          gl_Position = projectionMatrix * modelViewMatrix * vec4(d * pow(level, 1.35) * .97 * power, 1.);
        }`,
      fragmentShader: /* glsl */ `
        uniform float time; varying float level; varying vec2 angle;
        ${RAMP}
        void main() {
          if (level < .015) discard;
          vec2 grid = abs(fract(angle - .5) - .5) / fwidth(angle);
          float line = 1. - min(min(grid.x, grid.y), 1.);
          float wave = .5 + .5 * sin(level * 46. - time * 7.);
          float alpha = .10 + .24 * level + line * (.14 + .34 * level) + wave * .14 * level;
          gl_FragColor = vec4(ramp(level), alpha * smoothstep(.0, .25, level));
        }`,
    });
    const mesh = new Mesh(shape, material);
    mesh.frustumCulled = false;
    mesh.position.y = 0.03;
    this.world.add(mesh);
    return material;
  }

  private addPanel(): InstancedMesh {
    const base = new Mesh(new BoxGeometry(0.5, 0.03, 0.5), new MeshBasicMaterial({ color: 0x0a1250 }));
    this.world.add(base);
    const panel = new InstancedMesh(new BoxGeometry(0.045, 0.012, 0.045), new MeshBasicMaterial(), ELEMENTS ** 2);
    const spot = new Object3D();
    for (let i = 0; i < ELEMENTS ** 2; i++) {
      spot.position.set(((i % ELEMENTS) - 3.5) * 0.057, 0.021, (Math.floor(i / ELEMENTS) - 3.5) * 0.057);
      spot.updateMatrix();
      panel.setMatrixAt(i, spot.matrix);
      panel.setColorAt(i, new Color(1, 1, 1));
    }
    this.world.add(panel);
    return panel;
  }

  /** The foam spikes of an anechoic chamber, the room where antennas are measured. */
  private addFloor(): ShaderMaterial {
    const spots: Object3D[] = [];
    const step = 0.13;
    for (let i = -26; i <= 26; i++)
      for (let j = -26; j <= 26; j++) {
        const [x, z] = [i * step, j * step];
        if (Math.max(Math.abs(x), Math.abs(z)) < 0.34 || Math.hypot(x, z) > 3.3) continue;
        const spot = new Object3D();
        spot.position.set(x, 0, z);
        spot.rotation.y = Math.PI / 4;
        spot.updateMatrix();
        spots.push(spot);
      }
    const material = new ShaderMaterial({
      transparent: true,
      uniforms: { time: { value: 0 }, ping: { value: -9 }, aim: { value: this.aim }, fade: { value: 1 } },
      vertexShader: /* glsl */ `
        varying vec3 place; varying vec3 side; varying float up;
        void main() {
          vec4 p = instanceMatrix * vec4(position, 1.);
          side = normalize(mat3(instanceMatrix) * normal);
          up = position.y / .2 + .5;
          place = p.xyz;
          gl_Position = projectionMatrix * modelViewMatrix * p;
        }`,
      fragmentShader: /* glsl */ `
        uniform float time, ping, fade; uniform vec3 aim;
        varying vec3 place; varying vec3 side; varying float up;
        ${RAMP}
        void main() {
          float away = length(place.xz);
          float light = .35 + .65 * max(dot(side, normalize(vec3(-.5, .45, .75))), 0.);
          vec3 colour = mix(vec3(.050, .085, .40), vec3(.17, .27, .93), light * (.35 + .65 * up));
          // Light of the beam on the side it leans to, and one wave when it finds a mistake.
          float lean = max(dot(normalize(place.xz + 1e-4), normalize(aim.xz + 1e-4)), 0.);
          colour += ramp(.55) * exp(-away * 1.7) * (.10 + .34 * lean) * up;
          float ring = exp(-pow((away - (time - ping) * 1.9) * 7., 2.)) * exp(-(time - ping) * 1.2);
          colour += ramp(.8) * ring * up * .85;
          gl_FragColor = vec4(colour, smoothstep(3.3, 1.5, away) * fade);
        }`,
    });
    const cone = new ConeGeometry(0.088, 0.2, 4, 1).toNonIndexed();
    cone.computeVertexNormals();
    const floor = new InstancedMesh(cone, material, spots.length);
    spots.forEach((spot, i) => floor.setMatrixAt(i, spot.matrix));
    floor.position.y = -0.09;
    floor.frustumCulled = false;
    this.world.add(floor);
    return material;
  }

  private addDome(): void {
    const points: Vector3[] = [];
    const arc = (at: (t: number) => Vector3, parts: number) => {
      for (let i = 0; i < parts; i++) points.push(at(i / parts), at((i + 1) / parts));
    };
    for (let ring = 0; ring < 5; ring++) {
      const down = TOP + ((RIM + 0.12 - TOP) * ring) / 4;
      arc((t) => new Vector3().setFromSphericalCoords(1, down, t * Math.PI * 2), 96);
    }
    for (let line = 0; line < 16; line++)
      arc((t) => new Vector3().setFromSphericalCoords(1, TOP + t * (RIM + 0.12 - TOP), (line / 16) * Math.PI * 2), 20);
    const lines = new LineBasicMaterial({ color: 0x8fa2ff, transparent: true, opacity: 0.2, depthWrite: false });
    this.world.add(new LineSegments(new BufferGeometry().setFromPoints(points), lines));
  }

  private addDots(): ShaderMaterial {
    const shape = new BufferGeometry().setFromPoints(this.places);
    shape.setAttribute("fixed_", new BufferAttribute(new Float32Array(mistakes.map((m) => (m.fixed ? 1 : 0))), 1));
    shape.setAttribute("number", new BufferAttribute(new Float32Array(mistakes.map((_, i) => i)), 1));
    const material = new ShaderMaterial({
      transparent: true,
      depthWrite: false,
      uniforms: { scale: { value: 1 }, chosen: { value: -1 }, time: { value: 0 }, born: { value: calm ? 9 : 0 } },
      vertexShader: /* glsl */ `
        attribute float fixed_, number; uniform float scale, chosen, time, born;
        varying float isFixed, isActive;
        void main() {
          isFixed = fixed_; isActive = 1. - step(.5, abs(number - chosen));
          vec4 p = modelViewMatrix * vec4(position, 1.);
          float arrive = smoothstep(0., 1., born * 1.6 - number * .012);
          gl_PointSize = scale * arrive * (isActive > .5 ? 74. + 8. * sin(time * 6.) : 27.) / -p.z;
          gl_Position = projectionMatrix * p;
        }`,
      fragmentShader: /* glsl */ `
        varying float isFixed, isActive;
        void main() {
          float r = length(gl_PointCoord - .5) * 2.;
          vec3 colour = mix(vec3(1., .52, .38), vec3(.50, .96, .80), isFixed);
          float soft = fwidth(r) * 1.5;
          float ring = smoothstep(.62 - soft, .62, r) * (1. - smoothstep(.9 - soft, .9, r));
          float disc = 1. - smoothstep(.72 - soft, .72, r);
          float shape = mix(disc, ring, isFixed);
          float target = (1. - smoothstep(.2, .25, r)) + smoothstep(.80, .84, r) * (1. - smoothstep(.92, .98, r));
          shape = mix(shape, target, isActive);
          if (shape < .01) discard;
          gl_FragColor = vec4(mix(colour, vec3(1.), isActive * .15), shape);
        }`,
    });
    const dots = new Points(shape, material);
    dots.renderOrder = 2;
    this.world.add(dots);
    return material;
  }

  private resize(): void {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    if (!width || !height) return;
    this.size.set(width, height);
    const ratio = Math.min(devicePixelRatio, 1.75);
    this.renderer.setPixelRatio(ratio);
    this.renderer.setSize(width, height, false);
    this.dots.uniforms.scale!.value = ratio * Math.min(1.25, Math.max(0.8, height / 850)) * 2.4;
    this.camera.aspect = width / height;
    this.camera.fov = width > 900 ? 30 : Math.min(58, 30 / Math.min(1, this.camera.aspect * 1.15));
    if (!this.running) this.draw(0);
  }

  /** The visitor points somewhere, in pixels of the canvas. */
  point(x: number, y: number): void {
    this.pointer.set(x, y);
    this.touched = performance.now();
    let best = Infinity;
    this.screen.forEach((spot, i) => {
      const away = spot.distanceToSquared(this.pointer);
      if (away < best) [best, this.target] = [away, i];
    });
  }

  step(by: number): void {
    this.touched = performance.now() + 4000;
    this.target = (this.target + by + mistakes.length) % mistakes.length;
    if (calm) this.settle();
  }

  /** The next misspelled name, for example after a click on the button. */
  another(): void {
    this.touched = performance.now() + 4000;
    this.nextStop();
    if (calm) this.settle();
  }

  private nextStop(): void {
    this.stop_ = (this.stop_ + 11) % this.tour.length;
    this.target = this.tour[this.stop_] ?? 0;
  }

  private settle(): void {
    this.aim.copy(this.places[this.target]!);
    this.draw(0);
  }

  start(): void {
    if (this.running) return;
    if (calm) return this.settle();
    this.running = true;
    this.last = performance.now();
    requestAnimationFrame(this.frame);
  }

  stop(): void {
    this.running = false;
  }

  private frame = (now: number): void => {
    if (!this.running) return;
    const seconds = Math.min((now - this.last) / 1000, 0.05);
    this.last = now;
    // Nobody is steering: the beam looks around by itself.
    if (now - this.touched > 4500 && now - this.hopped > 2600) {
      this.hopped = now;
      this.nextStop();
    }
    this.draw(seconds);
    requestAnimationFrame(this.frame);
  };

  private draw(seconds: number): void {
    this.clock += seconds;
    const goal = this.places[this.target]!;
    this.aim.lerp(goal, 1 - Math.exp(-seconds * 7)).normalize();
    const locked = this.aim.dot(goal) > 0.9988;
    if (locked && this.locked !== this.target) this.floor.uniforms.ping!.value = this.clock;
    this.locked = locked ? this.target : -1;

    const side = calm ? 0 : (this.pointer.x / this.size.x - 0.5) * (1 - this.dive);
    const ease = this.dive * this.dive * (3 - 2 * this.dive);
    const angle = 0.42 + side * 0.22;
    const height = 0.36 + ease * (Math.PI / 2 - 0.361);
    const far = 4.35 + ease * 0.5;
    // Beside the headline on wide screens, above it on narrow ones. In the middle when seen from above.
    const { x: width, y: high } = this.size;
    const [right, up] = width > 900 ? [0.195, -0.02] : [0, 0.135];
    this.camera.setViewOffset(width, high, -width * right * (1 - ease), high * up * (1 - ease), width, high);
    const wanted = new Vector3(Math.sin(angle) * Math.cos(height), Math.sin(height), Math.cos(angle) * Math.cos(height)).multiplyScalar(far);
    this.camera.position.lerp(wanted, seconds ? 1 - Math.exp(-seconds * 9) : 1);
    this.camera.lookAt(0, 0.36 * (1 - ease), 0);
    this.camera.updateMatrixWorld();

    (this.beam.uniforms.turn!.value as Quaternion).setFromUnitVectors(UP, this.aim);
    for (const material of [this.beam, this.dots, this.floor]) material.uniforms.time!.value = this.clock;
    this.dots.uniforms.chosen!.value = this.target;
    this.dots.uniforms.born!.value += seconds;
    const colour = new Color();
    for (let i = 0; i < ELEMENTS ** 2; i++) {
      // Each antenna sends the same wave a little later. Those delays are what steers the beam.
      const delay = Math.PI * ((i % ELEMENTS) * this.aim.x + Math.floor(i / ELEMENTS) * this.aim.z);
      const wave = 0.5 + 0.5 * Math.cos(delay + this.clock * 5);
      this.panel.setColorAt(i, colour.setRGB(0.3 + 0.7 * wave, 0.36 + 0.42 * wave, 1 - 0.45 * wave));
    }
    this.panel.instanceColor!.needsUpdate = true;
    this.renderer.render(this.scene, this.camera);

    const spot = new Vector3();
    this.places.forEach((place, i) => {
      spot.copy(place).project(this.camera);
      this.screen[i]!.set(((spot.x + 1) / 2) * this.size.x, ((1 - spot.y) / 2) * this.size.y);
    });
    const { x, y } = this.screen[this.target]!;
    this.onAim({ index: this.target, x, y, locked });
  }
}
