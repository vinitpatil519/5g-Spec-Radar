// The antenna: 64 gold tiles in a metal case, on a stand that can turn and tilt.
import {
  BoxGeometry,
  CatmullRomCurve3,
  Color,
  CylinderGeometry,
  ExtrudeGeometry,
  Group,
  InstancedMesh,
  LatheGeometry,
  Mesh,
  MeshBasicMaterial,
  MeshPhysicalMaterial,
  MeshStandardMaterial,
  Object3D,
  Path,
  PlaneGeometry,
  Quaternion,
  Shape,
  SRGBColorSpace,
  TubeGeometry,
  Vector2,
  Vector3,
} from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";

import { SIDE } from "./beam";
import { ease } from "./glsl";

export const GROUND = -0.42;
const PITCH = 0.078;
const TICKS = 72;

/** Something heavy on a spring: it follows, passes the goal a little, and settles. */
class Heavy {
  at = 0;
  private speed = 0;
  follow(goal: number, seconds: number): number {
    if (!seconds) return (this.at = goal);
    for (let i = 0; i < 4; i++) {
      this.speed += ((goal - this.at) * 70 - this.speed * 11) * (seconds / 4);
      this.at += this.speed * (seconds / 4);
    }
    return this.at;
  }
}

function roundedSquare<T extends Path>(path: T, half: number, r: number): T {
  path.moveTo(-half + r, -half);
  path.absarc(half - r, -half + r, r, -Math.PI / 2, 0, false);
  path.absarc(half - r, half - r, r, 0, Math.PI / 2, false);
  path.absarc(-half + r, half - r, r, Math.PI / 2, Math.PI, false);
  path.absarc(-half + r, -half + r, r, Math.PI, Math.PI * 1.5, false);
  return path;
}

function frame(outer: number, inner: number, r: number, depth: number, bevel: number): ExtrudeGeometry {
  const shape = roundedSquare(new Shape(), outer, r);
  shape.holes.push(roundedSquare(new Path(), inner, Math.max(r - (outer - inner), 0.004)));
  const shaped = new ExtrudeGeometry(shape, { depth, bevelEnabled: bevel > 0, bevelSize: bevel, bevelThickness: bevel, bevelSegments: 3, curveSegments: 10 });
  return shaped.rotateX(-Math.PI / 2) as ExtrudeGeometry;
}

export class Device {
  readonly group = new Group();
  readonly head = new Group();
  readonly gain = new Float32Array(SIDE * SIDE).fill(1); // follows `on` softly
  readonly on = new Array<boolean>(SIDE * SIDE).fill(true);
  hover = -1;
  private turning = new Group();
  private yaw = new Heavy();
  private tilt = new Heavy();
  private heading = 0;
  private tiles: InstancedMesh;
  private ticks: InstancedMesh;
  private glow = new MeshBasicMaterial({ color: 0xffbd5c, toneMapped: false });
  private spot = new Object3D();
  private colour = new Color();

  constructor() {
    const steel = new MeshStandardMaterial({ color: 0xb4c1ff, metalness: 1, roughness: 0.3 });
    const dark = new MeshPhysicalMaterial({ color: 0x1c2a9c, metalness: 0.7, roughness: 0.36, clearcoat: 0.7, clearcoatRoughness: 0.25 });
    const put = (shape: ConstructorParameters<typeof Mesh>[0], material: ConstructorParameters<typeof Mesh>[1], to: Group, x = 0, y = 0, z = 0) => {
      const mesh = new Mesh(shape, material);
      mesh.position.set(x, y, z);
      to.add(mesh);
      return mesh;
    };

    // Head
    put(new RoundedBoxGeometry(0.72, 0.09, 0.72, 4, 0.024), dark, this.head, 0, -0.058);
    put(frame(0.356, 0.329, 0.03, 0.012, 0.004), steel, this.head, 0, -0.012);
    put(frame(0.329, 0.3245, 0.012, 0.008, 0), this.glow, this.head, 0, -0.012);
    const board = put(new PlaneGeometry(0.65, 0.65), new MeshStandardMaterial({ color: 0x0c1566, metalness: 0.3, roughness: 0.5 }), this.head, 0, -0.0125);
    board.rotation.x = -Math.PI / 2;
    // Copies of the materials: three.js looks for another program when instances and single parts share one.
    const fins = new InstancedMesh(new BoxGeometry(0.62, 0.07, 0.009), steel.clone(), 17);
    for (let i = 0; i < 17; i++) this.place(fins, i, 0, -0.135, (i - 8) * 0.0385);
    this.head.add(fins);
    const screws = new InstancedMesh(new CylinderGeometry(0.009, 0.009, 0.01, 6), dark.clone(), 4);
    [[1, 1], [1, -1], [-1, 1], [-1, -1]].forEach(([x, z], i) => this.place(screws, i, x! * 0.338, 0.006, z! * 0.338));
    this.head.add(screws);
    const gold = new MeshPhysicalMaterial({ metalness: 0.85, roughness: 0.24, clearcoat: 1, clearcoatRoughness: 0.12 });
    gold.onBeforeCompile = (shader) => {
      shader.fragmentShader = shader.fragmentShader.replace(
        "#include <emissivemap_fragment>",
        "#include <emissivemap_fragment>\n  totalEmissiveRadiance += vColor.rgb * .62;",
      );
    };
    this.tiles = new InstancedMesh(new RoundedBoxGeometry(0.062, 0.018, 0.062, 3, 0.006), gold, SIDE * SIDE);
    for (let i = 0; i < SIDE * SIDE; i++) this.tiles.setColorAt(i, this.colour.setRGB(1, 1, 1));
    this.tiles.frustumCulled = false;
    this.head.add(this.tiles);

    // The fork that holds the head
    const arm = new Shape();
    arm.moveTo(-0.13, GROUND + 0.06);
    arm.lineTo(0.13, GROUND + 0.06);
    arm.lineTo(0.064, -0.075);
    arm.absarc(0, -0.055, 0.068, -0.3, Math.PI + 0.3, false);
    arm.closePath();
    const armShape = new ExtrudeGeometry(arm, { depth: 0.036, bevelEnabled: true, bevelSize: 0.007, bevelThickness: 0.007, bevelSegments: 3, curveSegments: 20 });
    armShape.translate(0, 0, -0.018).rotateY(Math.PI / 2);
    for (const side of [-1, 1]) {
      put(armShape, dark, this.turning, side * 0.412);
      const axle = put(new CylinderGeometry(0.043, 0.043, 0.075, 28), steel, this.turning, side * 0.412, -0.055);
      axle.rotation.z = Math.PI / 2;
      const light = put(new CylinderGeometry(0.017, 0.017, 0.079, 20), this.glow, this.turning, side * 0.412, -0.055);
      light.rotation.z = Math.PI / 2;
    }
    put(new CylinderGeometry(0.485, 0.5, 0.045, 72), dark, this.turning, 0, GROUND + 0.05);
    for (const x of [-0.09, 0.09]) {
      const way = new CatmullRomCurve3([[x, -0.1, -0.33], [x, -0.17, -0.46], [x * 1.4, -0.31, -0.43], [x * 1.5, GROUND + 0.07, -0.33]].map(([a, b, c]) => new Vector3(a, b, c)));
      put(new TubeGeometry(way, 28, 0.013, 10), new MeshStandardMaterial({ color: 0x0a1150, roughness: 0.6 }), this.turning);
      put(new CylinderGeometry(0.021, 0.021, 0.05, 16), steel, this.turning, x * 1.5, GROUND + 0.09, -0.33);
    }

    // The base with its dial
    const profile = [[0.63, -0.06], [0.622, 0.03], [0.605, 0.042], [0.515, 0.042], [0.51, 0.03], [0, 0.03]].map(([x, y]) => new Vector2(x, y));
    put(new LatheGeometry(profile, 96), dark, this.group, 0, GROUND);
    this.ticks = new InstancedMesh(new BoxGeometry(0.007, 0.006, 0.042), new MeshBasicMaterial({ toneMapped: false }), TICKS);
    for (let i = 0; i < TICKS; i++) {
      const around = (i / TICKS) * Math.PI * 2;
      this.spot.rotation.y = around;
      this.spot.scale.z = i % 6 ? 0.55 : 1;
      this.place(this.ticks, i, Math.sin(around) * 0.56, GROUND + 0.044, Math.cos(around) * 0.56);
      this.ticks.setColorAt(i, this.colour.setRGB(1, 1, 1));
    }
    this.spot.rotation.y = 0;
    this.spot.scale.z = 1;
    this.group.add(this.ticks, this.turning);
    this.turning.add(this.head);
  }

  private place(mesh: InstancedMesh, i: number, x: number, y: number, z: number): void {
    this.spot.position.set(x, y, z);
    this.spot.updateMatrix();
    mesh.setMatrixAt(i, this.spot.matrix);
  }

  /** Turns the machine towards the aim. Returns the aim as the array itself sees it. */
  update(aim: Vector3, seconds: number, clock: number, locked: number): Vector3 {
    const down = Math.acos(Math.min(aim.y, 1));
    if (down > 0.12) this.heading = Math.atan2(aim.x, aim.z);
    // Leaning back is faster than turning half around.
    let away = Math.atan2(Math.sin(this.heading - this.yaw.at), Math.cos(this.heading - this.yaw.at));
    let lean = Math.min(down * 0.55, 0.62);
    if (Math.abs(away) > Math.PI / 2) {
      away -= Math.sign(away) * Math.PI;
      lean = -lean;
    }
    this.turning.rotation.y = this.yaw.follow(this.yaw.at + away, seconds);
    this.head.rotation.x = this.tilt.follow(lean, seconds);
    this.group.updateMatrixWorld();
    const local = aim.clone().applyQuaternion(this.head.getWorldQuaternion(new Quaternion()).invert()).normalize();

    for (let i = 0; i < SIDE * SIDE; i++) {
      const [x, z] = [(i % SIDE) - (SIDE - 1) / 2, Math.floor(i / SIDE) - (SIDE - 1) / 2];
      this.gain[i] = ease(this.gain[i]!, this.on[i] ? 1 : 0, 9, seconds);
      // Each antenna sends the same wave a little later. Those delays are what steers the beam.
      const wave = (0.5 + 0.5 * Math.cos(Math.PI * (x * local.x + z * local.z) - clock * 5)) * this.gain[i]!;
      const lift = this.hover === i ? 0.012 : 0;
      this.place(this.tiles, i, x * PITCH, -0.004 + 0.013 * wave + lift - 0.012 * (1 - this.gain[i]!), z * PITCH);
      const [low, high] = [0.12 + 0.18 * this.gain[i]!, this.hover === i ? 0.25 : 0];
      this.colour.setRGB(low + 0.7 * wave + high, low * 1.2 + 0.42 * wave + high, 0.42 + 0.58 * this.gain[i]! - 0.45 * wave + high, SRGBColorSpace);
      this.tiles.setColorAt(i, this.colour);
    }
    this.tiles.instanceMatrix.needsUpdate = true;
    this.tiles.instanceColor!.needsUpdate = true;

    for (let i = 0; i < TICKS; i++) {
      const off = Math.atan2(Math.sin((i / TICKS) * Math.PI * 2 - this.heading), Math.cos((i / TICKS) * Math.PI * 2 - this.heading));
      const lit = Math.exp(-((off / 0.2) ** 2)) * Math.min(down * 4, 1);
      this.ticks.setColorAt(i, this.colour.setRGB(0.22 + 0.78 * lit, 0.32 + 0.44 * lit, 0.95 - 0.55 * lit, SRGBColorSpace));
    }
    this.ticks.instanceColor!.needsUpdate = true;
    this.glow.color.setRGB(1, 0.62 + 0.2 * locked, 0.3 + 0.45 * locked, SRGBColorSpace);
    return local;
  }

  /** The tile at a point of the head, or -1. */
  tileAt(point: Vector3): number {
    const [x, z] = [Math.floor(point.x / PITCH + SIDE / 2), Math.floor(point.z / PITCH + SIDE / 2)];
    return x < 0 || z < 0 || x >= SIDE || z >= SIDE ? -1 : z * SIDE + x;
  }
}
