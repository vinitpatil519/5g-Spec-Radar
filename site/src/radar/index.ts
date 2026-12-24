// The figure on the first screen: a phased array below a radome. Its beam points at real mistakes.
import {
  Color,
  DirectionalLight,
  DoubleSide,
  Mesh,
  MeshBasicMaterial,
  NeutralToneMapping,
  PerspectiveCamera,
  Plane,
  PlaneGeometry,
  PMREMGenerator,
  Ray,
  Scene,
  Sphere,
  type Texture,
  Vector2,
  Vector3,
  Vector4,
  WebGLRenderer,
} from "three";

import { calm, mistakes } from "../facts";
import { Beam } from "./beam";
import { Chamber } from "./chamber";
import { Device, GROUND } from "./device";
import { Dome, type Shared } from "./dome";
import { ease, mix, smooth } from "./glsl";

const FAR = 4.7; // distance of the camera
const PITCH = 0.3; // its height, as an angle
const WIDE = 2.12; // what has to fit into the box of the figure: the dome and a little air
const HIGH = 1.8;
const SLOW = 1 / 42; // seconds per picture; a slower device gets fewer pixels
const STUCK = 1 / 9; // and if it is still this slow, only pictures that are needed
const TAP = 9; // pixels that a finger may move during a tap

export interface Aim {
  index: number; // the mistake that the beam has found, or -1
  x: number; // on the screen, in pixels
  y: number;
}

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** What the metal mirrors: the blue room and its lamps. */
function surroundings(renderer: WebGLRenderer): Texture {
  const room = new Scene();
  room.background = new Color(0x2238c4);
  const lamp = (colour: number, power: number, width: number, height: number, x: number, y: number, z: number) => {
    const mesh = new Mesh(new PlaneGeometry(width, height), new MeshBasicMaterial({ color: new Color(colour).multiplyScalar(power), side: DoubleSide }));
    mesh.position.set(x, y, z);
    mesh.lookAt(0, 0, 0);
    room.add(mesh);
  };
  lamp(0xe6ecff, 9, 4, 2, -4, 5, 4);
  lamp(0xcdd7ff, 5, 2, 5, 6, 2, 1);
  lamp(0x9a5cff, 4, 5, 2, 0, 1, -6);
  lamp(0xffbd5c, 3, 3, 1, 2, -0.5, 5);
  return new PMREMGenerator(renderer).fromScene(room, 0.03).texture;
}

export class Radar {
  dive = 0; // 0: beside the dome. 1: straight above it, like a radar screen.
  onAim: (aim: Aim) => void = () => {};
  onArray: (on: number) => void = () => {};
  onZoom: (zoom: number) => void = () => {};

  private renderer: WebGLRenderer;
  private scene = new Scene();
  private camera = new PerspectiveCamera(30, 1, 0.1, 40);
  private shared: Shared = {
    time: { value: 0 },
    born: { value: calm ? 9 : 0 },
    aim: { value: new Vector3(0.25, 1, 0.2).normalize() },
    touch: { value: new Vector3(0, 1, 0) },
    hand: { value: new Vector3() },
    push: { value: 0 },
    pings: { value: [0, 1, 2].map(() => new Vector4(0, 1, 0, -99)) },
    force: { value: [0, 0, 0] },
  };
  private device = new Device();
  private beam: Beam;
  private dome = new Dome(this.shared);

  // Where the beam goes
  private goal = new Vector3();
  private target = -1;
  private locked = -1;
  private power = 0;
  private waves = 0;
  private screen = this.dome.places.map(() => new Vector3()); // x and y in pixels, z above 0 on the near side

  // Misspelled names are the easiest ones to understand, so the tour shows only those.
  private tour = mistakes.flatMap((m, i) => (m.fix && m.why.startsWith("misspelled") ? [i] : []));
  private tourStop = Math.max(0, this.tour.findIndex((i) => mistakes[i]!.name === "VarMeasRelectionConfig"));
  private quiet = 0; // until then the visitor steers
  private hopped = performance.now() + 2500; // the first stop is a little longer

  // The hand of the visitor
  private pointer = new Vector2(-1, -1);
  private hovers = false;
  private fingers = new Map<number, Vector2>();
  private travel = 0;
  private paint?: boolean;
  private kept: boolean[] = []; // the antennas before this touch
  private ray = new Ray();
  private ball = new Sphere(new Vector3(), 1);
  private floor = new Plane(new Vector3(0, 1, 0), -GROUND);

  // The camera
  private yaw = 0.42;
  private pitch = PITCH;
  private zoom = 1;
  private spin = 0;
  private turn?: number; // where the camera wants to go by itself
  private sway = new Vector2();
  private tilt = new Vector2(); // of the phone

  private size = new Vector2(1, 1);
  private boxes = { beside: { x: 0, y: 0, width: 1, height: 1 }, above: { x: 0, y: 0, width: 1, height: 1 } };
  private unit = 1; // pixels per unit of the scene
  private full = Math.min(devicePixelRatio, 2);
  private ratio = this.full;
  private still = calm; // no motion: every change draws one picture
  private running = false;
  private began = 0;
  private last = 0;
  private times: number[] = [];
  private slower?: { usual: number; ratio: number }; // before the last step down
  private drawn = -1; // the dive in the last picture
  private spot = new Vector3();

  /** `box`: the part of the canvas that the figure should fill, in pixels. It moves when the camera dives. */
  constructor(private canvas: HTMLCanvasElement, private box: (above: boolean) => Box) {
    this.renderer = new WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    this.renderer.toneMapping = NeutralToneMapping;
    const small = Math.min(screen.width, screen.height) < 700;
    this.beam = new Beam(this.device.gain, small);
    this.device.head.add(this.beam.group);
    const lamp = new DirectionalLight(0xdfe6ff, 2.2);
    lamp.position.set(-2, 4, 3);
    this.scene.add(lamp, new Chamber(this.shared, small).group, this.device.group, this.dome.group);
    this.scene.environment = surroundings(this.renderer);
    canvas.addEventListener("webglcontextrestored", () => (this.scene.environment = surroundings(this.renderer)));
    this.visit(this.tour[this.tourStop] ?? 0);
    this.yaw = this.turn ?? this.yaw;
    this.listen();
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
  }

  // Input

  private listen(): void {
    const { canvas } = this;
    canvas.addEventListener("pointerdown", this.down);
    canvas.addEventListener("pointermove", this.move);
    canvas.addEventListener("pointerup", this.up);
    canvas.addEventListener("pointercancel", this.up);
    canvas.addEventListener("pointerleave", () => {
      this.hovers = false;
      this.device.hover = -1;
      this.changed();
    });
    // The wheel scrolls the page. A pinch on a touchpad arrives as a wheel with the control key.
    canvas.addEventListener("wheel", (event) => {
      if (!event.ctrlKey) return;
      event.preventDefault();
      this.zoomBy(Math.exp(-event.deltaY * 0.01));
    }, { passive: false });
    // Phones without this sensor, or that ask for permission first, are left alone.
    if (!calm && matchMedia("(pointer: coarse)").matches && "DeviceOrientationEvent" in window && !("requestPermission" in DeviceOrientationEvent))
      addEventListener("deviceorientation", (event) => {
        const { beta, gamma } = event as DeviceOrientationEvent;
        if (beta === null || gamma === null) return;
        this.tilt.set(Math.max(-1, Math.min(1, gamma / 30)), Math.max(-1, Math.min(1, (beta - 45) / 30)));
      });
  }

  private place(event: PointerEvent): Vector2 {
    const { left, top } = this.canvas.getBoundingClientRect();
    return new Vector2(event.clientX - left, event.clientY - top);
  }

  private down = (event: PointerEvent): void => {
    if (event.button > 0) return;
    this.canvas.setPointerCapture(event.pointerId);
    this.pointer.copy(this.place(event));
    this.fingers.set(event.pointerId, this.pointer.clone());
    this.travel = this.fingers.size > 1 ? Infinity : 0;
    this.spin = 0;
    this.turn = undefined;
    this.quiet = performance.now() + 9000;
    const tile = this.tileUnderPointer();
    this.paint = tile < 0 || this.fingers.size > 1 ? undefined : !this.device.on[tile];
    this.kept = [...this.device.on];
  };

  private move = (event: PointerEvent): void => {
    const now = this.place(event);
    const before = this.fingers.get(event.pointerId);
    this.pointer.copy(now);
    this.quiet = Math.max(this.quiet, performance.now() + 4500);
    if (!before) {
      this.hovers = event.pointerType !== "touch";
      return this.changed();
    }
    const [dx, dy] = [now.x - before.x, now.y - before.y];
    if (this.fingers.size === 2) {
      const other = [...this.fingers].find(([id]) => id !== event.pointerId)![1];
      this.zoomBy(now.distanceTo(other) / Math.max(before.distanceTo(other), 1));
    }
    before.copy(now);
    this.travel += Math.abs(dx) + Math.abs(dy);
    if (this.travel < TAP) return;
    if (this.paint !== undefined) this.switchTile(this.tileUnderPointer(), this.paint);
    else {
      const speed = 4.6 / Math.min(this.size.x, 1000) / this.fingers.size;
      this.yaw -= dx * speed;
      this.pitch = Math.min(Math.max(this.pitch + dy * speed * 0.7, 0.04), 1.35);
      this.spin = mix(this.spin, (-dx * speed) / Math.max((event.timeStamp - this.touched) / 1000, 0.004), 0.4);
    }
    this.touched = event.timeStamp;
    this.changed();
  };
  private touched = 0;

  private up = (event: PointerEvent): void => {
    if (!this.fingers.delete(event.pointerId)) return;
    if (event.type === "pointercancel") this.kept.forEach((on, tile) => this.switchTile(tile, on)); // the finger scrolled the page
    else if (this.travel < TAP) this.tap(event.pointerType === "touch" ? 56 : 40);
    if (event.timeStamp - this.touched > 60) this.spin = 0; // it was held still before it was let go
    this.paint = undefined;
    this.changed();
  };

  private tap(reach: number): void {
    const tile = this.tileUnderPointer();
    if (tile >= 0) this.switchTile(tile, !this.device.on[tile]);
    else {
      this.pick(reach);
      this.ping(this.goal, 1);
    }
    navigator.vibrate?.(8);
  }

  /** One antenna on or off. The beam is the sum of all of them, so its shape changes at once. */
  private switchTile(tile: number, on: boolean): void {
    if (tile < 0 || this.device.on[tile] === on) return;
    this.device.on[tile] = on;
    this.tellArray();
  }

  allOn(): void {
    this.device.on.fill(true);
    this.tellArray();
    this.changed();
  }

  private tellArray(): void {
    this.onArray(this.device.on.filter(Boolean).length);
  }

  zoomBy(factor: number): void {
    this.zoom = Math.min(Math.max(this.zoom * factor, 0.8), 2.1);
    this.quiet = performance.now() + 9000;
    this.changed();
  }

  /** The next or the last mistake around the dome, for the arrow keys. */
  step(by: number): void {
    this.hovers = false;
    this.quiet = performance.now() + 9000;
    this.visit((Math.max(this.target, 0) + by + mistakes.length) % mistakes.length);
    this.changed();
  }

  /** The next misspelled name, for example after a click on the button. */
  another(): void {
    this.hovers = false;
    this.quiet = performance.now() + 9000;
    this.nextStop();
    this.changed();
  }

  // Aim

  private nextStop(): void {
    this.hopped = performance.now();
    this.tourStop = (this.tourStop + 11) % this.tour.length;
    this.visit(this.tour[this.tourStop] ?? 0);
  }

  /** Aims at a mistake, and turns the scene until the beam is seen from the side. */
  private visit(index: number): void {
    this.target = index;
    this.goal.copy(this.dome.places[index]!);
    const around = Math.atan2(this.goal.x, this.goal.z);
    const off = Math.atan2(Math.sin(this.yaw - around), Math.cos(this.yaw - around));
    const wanted = Math.min(Math.max(Math.abs(off), 0.55), 1.5) * (Math.sign(off) || 1);
    this.turn = this.yaw + wanted - off;
  }

  private ping(from: Vector3, force: number): void {
    this.waves = (this.waves + 1) % 3;
    this.shared.pings.value[this.waves]!.set(from.x, from.y, from.z, this.shared.time.value);
    this.shared.force.value[this.waves] = this.still ? 0 : force;
  }

  private look(): Ray {
    const { x, y } = this.pointer;
    this.spot.set((x / this.size.x) * 2 - 1, 1 - (y / this.size.y) * 2, 0.5).unproject(this.camera);
    this.ray.origin.copy(this.camera.position);
    this.ray.direction.copy(this.spot).sub(this.ray.origin).normalize();
    return this.ray;
  }

  private tileUnderPointer(): number {
    const ray = this.look().clone().applyMatrix4(this.device.head.matrixWorld.clone().invert());
    const point = ray.intersectPlane(new Plane(new Vector3(0, 1, 0), 0), this.spot);
    return point && ray.direction.y < 0 ? this.device.tileAt(point) : -1;
  }

  /** What the visitor points at: a mistake close to the pointer, or else that place on the dome. */
  private pick(reach: number): void {
    const { x, y } = this.pointer;
    let best = reach;
    let found = -1;
    this.screen.forEach((spot, i) => {
      const away = Math.hypot(spot.x - x, spot.y - y) * (spot.z > 0 ? 1 : 1.4) - (i === this.target ? 3 : 0);
      if (away < best) [best, found] = [away, i];
    });
    this.device.hover = best > 14 && !this.fingers.size ? this.tileUnderPointer() : -1;
    if (this.device.hover >= 0) return;
    this.target = found;
    if (found >= 0) this.goal.copy(this.dome.places[found]!);
    else {
      const ray = this.look();
      if (!ray.intersectSphere(this.ball, this.goal)) ray.closestPointToPoint(this.ball.center, this.goal);
      this.goal.y = Math.max(this.goal.y, 0.16);
      this.goal.normalize();
    }
  }

  // Picture

  resize(): void {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    if (!width || !height) return;
    this.size.set(width, height);
    this.boxes = { beside: this.box(false), above: this.box(true) };
    this.renderer.setPixelRatio(this.ratio);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    if (!this.running) this.draw(0);
  }

  /** Without motion there is no loop, so every change draws one picture. */
  private changed(): void {
    if (!this.still) return;
    if (this.hovers && !this.fingers.size) this.pick(40);
    this.draw(0);
  }

  start(): void {
    if (this.running) return;
    if (calm) return this.draw(0);
    this.running = true;
    this.began = this.last = performance.now();
    requestAnimationFrame(this.frame);
  }

  stop(): void {
    this.running = false;
  }

  private frame = (now: number): void => {
    if (!this.running) return;
    requestAnimationFrame(this.frame);
    const seconds = Math.max(now - this.last, 0) / 1000;
    this.last = now;
    const steers = performance.now() < this.quiet;
    // Nobody is steering: the beam looks around by itself.
    const hop = !steers && now - this.hopped > 3200;
    if (hop) this.nextStop();
    if (this.still) {
      if (hop || this.dive !== this.drawn) this.draw(0);
      return;
    }
    if (now - this.began > 1200) this.watch(seconds);
    if (steers && this.hovers && !this.fingers.size) this.pick(40);
    this.shared.born.value += Math.min(seconds, 0.3);
    this.draw(Math.min(seconds, 0.1));
  };

  /** A slow device gets fewer pixels. If that does not help, something else is slow, and the pixels come back. */
  private watch(seconds: number): void {
    this.times.push(seconds);
    if (this.times.length < 45 && this.times.reduce((a, b) => a + b) < 1.5) return;
    const usual = this.times.sort((a, b) => a - b)[this.times.length >> 1]!; // one long pause says nothing
    this.times = [];
    if (usual < SLOW) return;
    if (this.slower && usual > this.slower.usual * 0.93) {
      this.ratio = this.slower.ratio;
      this.still = usual > STUCK;
    } else if (this.ratio > 0.5) {
      this.slower = { usual, ratio: this.ratio };
      this.ratio = Math.max(0.5, this.ratio * Math.min(0.85, Math.max(0.5, Math.sqrt(SLOW / usual))));
    } else this.still = usual > STUCK;
    if (this.still) {
      this.ratio = Math.min(this.full, 1); // single pictures may take longer, so they can be sharp
      this.shared.born.value = 9;
    }
    this.resize();
  }

  private draw(seconds: number): void {
    const { time, born, aim, touch, hand, push } = this.shared;
    time.value += seconds;
    this.drawn = this.dive;

    // Beam
    aim.value.lerp(this.goal, 1 - ease(1, 0, 13, seconds)).normalize();
    const found = this.target >= 0 && born.value > 1.7 && aim.value.dot(this.goal) > 0.9992 ? this.target : -1;
    if (found >= 0 && found !== this.locked) this.ping(this.goal, 0.55);
    this.locked = found;
    this.power = ease(this.power, found >= 0 ? 1 : 0.72, 8, seconds);

    // Hand
    const presses = !this.still && (this.fingers.size > 0 || (this.hovers && performance.now() < this.quiet));
    const near = presses && this.look().intersectSphere(this.ball, this.spot);
    if (near) touch.value.lerp(this.spot.normalize(), 1 - ease(1, 0, 16, seconds)).normalize();
    push.value = ease(push.value, near ? 1 : presses ? 0.5 : 0, 9, seconds);
    if (presses && this.look().intersectPlane(this.floor, this.spot)) hand.value.lerp(this.spot, 1 - ease(1, 0, 12, seconds));

    this.moveCamera(seconds);
    const scale = this.ratio * Math.min(1.3, Math.max(0.85, this.unit / 330));
    const local = this.device.update(aim.value, seconds, time.value, found >= 0 ? 1 : 0);
    this.beam.update(local, 0.98 * smooth(born.value - 0.7), this.power, time.value, scale);
    this.dome.update(found, scale * 1.55);
    this.renderer.render(this.scene, this.camera);

    this.dome.places.forEach((place, i) => {
      this.spot.copy(place).project(this.camera);
      const side = place.dot(this.camera.position) - 1; // above 0 on the near side of the dome
      this.screen[i]!.set(((this.spot.x + 1) / 2) * this.size.x, ((1 - this.spot.y) / 2) * this.size.y, side);
    });
    this.onZoom(this.zoom);
    this.spot.copy(aim.value).project(this.camera);
    this.onAim({ index: found, x: ((this.spot.x + 1) / 2) * this.size.x, y: ((1 - this.spot.y) / 2) * this.size.y });
    this.canvas.style.cursor = this.fingers.size ? "grabbing" : this.device.hover >= 0 || this.target >= 0 ? "pointer" : "grab";
  }

  private moveCamera(seconds: number): void {
    const free = this.fingers.size === 0;
    if (free && this.turn !== undefined) this.yaw = ease(this.yaw, this.turn, 2.4, seconds);
    else if (free) {
      this.yaw += this.spin * seconds;
      this.spin = ease(this.spin, 0, 2.6, seconds);
    }
    if (performance.now() > this.quiet) {
      this.pitch = ease(this.pitch, PITCH, 1.2, seconds);
      this.zoom = ease(this.zoom, 1, 1.2, seconds);
    }
    const [x, y] = this.hovers && free ? [this.pointer.x / this.size.x - 0.5, this.pointer.y / this.size.y - 0.5] : [this.tilt.x * 0.6, this.tilt.y * 0.6];
    this.sway.set(ease(this.sway.x, this.still ? 0 : x, 5, seconds), ease(this.sway.y, this.still ? 0 : y, 5, seconds));

    const dive = smooth(this.dive);
    const come = 1 - smooth(this.shared.born.value / 2.2); // the camera arrives from far away
    const angle = this.yaw + this.sway.x * 0.24 * (1 - dive) - come * 0.9;
    const height = mix(this.pitch + this.sway.y * 0.12 + come * 0.25, Math.PI / 2 - 0.001, dive);
    const far = mix(FAR / this.zoom, FAR, dive) + come * 2;
    const focus = (1 - 1 / Math.max(this.zoom, 1)) * 0.8 * (1 - dive);
    this.camera.position.setFromSphericalCoords(far, Math.PI / 2 - height, angle);
    this.spot.set(0, 0.24 * (1 - dive), 0).lerp(this.shared.aim.value, focus);
    this.camera.lookAt(this.spot);

    const { x: width, y: high } = this.size;
    const { beside, above } = this.boxes;
    const [w, h] = [mix(beside.width, above.width, dive), mix(beside.height, above.height, dive)];
    this.unit = Math.min(w / WIDE, h / mix(HIGH, WIDE, dive));
    this.camera.fov = (Math.atan(high / (2 * this.unit * FAR)) * 360) / Math.PI;
    this.camera.setViewOffset(width, high, (width - w) / 2 - mix(beside.x, above.x, dive), (high - h) / 2 - mix(beside.y, above.y, dive), width, high);
    this.camera.updateMatrixWorld();
  }
}
