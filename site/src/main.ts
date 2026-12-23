import "@fontsource-variable/anybody/wdth.css";
import "@fontsource-variable/archivo/wdth.css";
import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import Lenis from "lenis";
import "lenis/dist/lenis.css";

import { startAgent } from "./agent";
import { open as openChecker } from "./checker";
import { calm, mistakes, reason, status } from "./facts";
import { startHistory } from "./history";
import type { Radar } from "./radar";

gsap.registerPlugin(ScrollTrigger);

const get = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

// Scrolling

const lenis = calm ? undefined : new Lenis({ anchors: true });
if (lenis) {
  lenis.on("scroll", ScrollTrigger.update);
  gsap.ticker.add((time) => lenis.raf(time * 1000));
  gsap.ticker.lagSmoothing(0);
}

// First screen: the letters of the headline get wider where the beam points

const letters: { element: HTMLElement; x: number; y: number; gain: number }[] = [];

function splitHeadline(): void {
  document.querySelectorAll<HTMLElement>("h1 .line").forEach((line) => {
    const words = line.textContent ?? "";
    line.textContent = "";
    for (const letter of words) {
      const element = document.createElement("span");
      element.textContent = letter;
      line.append(element);
      if (letter !== " ") letters.push({ element, x: 0, y: 0, gain: 0 });
    }
  });
}

function measureHeadline(): void {
  const stage = document.querySelector(".stage")!.getBoundingClientRect();
  for (const letter of letters) {
    const box = letter.element.getBoundingClientRect();
    letter.x = box.left + box.width / 2 - stage.left;
    letter.y = box.top + box.height / 2 - stage.top;
  }
}

function stretch(x: number, y: number): void {
  for (const letter of letters) {
    const away = ((letter.x - x) / 260) ** 2 + ((letter.y - y) / 210) ** 2;
    const gain = letter.gain + (Math.exp(-away) - letter.gain) * 0.12;
    if (Math.abs(gain - letter.gain) < 0.002) continue;
    letter.gain = gain;
    letter.element.style.fontVariationSettings = `"wdth" ${(92 + 46 * gain).toFixed(1)}, "wght" ${(600 + 260 * gain).toFixed(0)}`;
  }
}

/** Section headings open like the beam: narrow at the bottom of the screen, wide where people read. */
function widenHeadings(): void {
  if (calm || !matchMedia("(min-width: 901px)").matches) return;
  document.querySelectorAll<HTMLElement>("h2").forEach((heading) => {
    heading.style.minHeight = `${heading.offsetHeight}px`; // a narrow heading may need fewer lines
    gsap.fromTo(heading, { "--wide": 50 }, {
      "--wide": 100,
      ease: "power2.out",
      scrollTrigger: { trigger: heading, start: "top bottom", end: "top 45%", scrub: 0.5 },
    });
  });
}

async function startRadar(): Promise<void> {
  const canvas = get<HTMLCanvasElement>("radar");
  const stage = document.querySelector<HTMLElement>(".stage")!;
  const readout = get("readout");
  let radar: Radar;
  try {
    radar = new (await import("./radar")).Radar(canvas);
  } catch (error) {
    console.warn("No 3D in this browser, so the picture is used instead.", error);
    stage.classList.add("flat");
    return;
  }
  const [name, where, state] = ["strong", ".where", ".state"].map((s) => readout.querySelector<HTMLElement>(s)!);
  const roomy = matchMedia("(min-width: 901px) and (pointer: fine)").matches && !calm;
  let shown = -1;
  let size: [number, number] = [0, 0];
  radar.onAim = ({ index, x, y, locked }) => {
    readout.classList.toggle("on", locked && (radar.dive < 0.25 || radar.dive > 0.9));
    if (locked && shown !== index) {
      shown = index;
      const mistake = mistakes[index]!;
      name!.textContent = mistake.name;
      where!.textContent = reason(mistake);
      state!.textContent = status(mistake);
      readout.classList.toggle("fixed", mistake.fixed !== "");
      size = [readout.offsetWidth, readout.offsetHeight];
    }
    // Above the point, because the beam comes from below. Never outside the screen.
    const left = Math.min(Math.max(x - size[0] / 2, 12), stage.clientWidth - size[0] - 12);
    readout.style.transform = `translate(${left}px, ${Math.max(y - size[1] - 26, 66)}px)`;
    if (roomy && radar.dive < 0.4) stretch(x, y);
  };
  const point = (event: PointerEvent) => {
    const box = canvas.getBoundingClientRect();
    radar.point(event.clientX - box.left, event.clientY - box.top);
  };
  stage.addEventListener("pointermove", point);
  stage.addEventListener("pointerdown", point);
  canvas.addEventListener("keydown", (event) => {
    const by = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[event.key];
    if (!by) return;
    event.preventDefault();
    radar.step(by);
  });
  get("another").onclick = () => radar.another();
  new IntersectionObserver(([entry]) => (entry!.isIntersecting ? radar.start() : radar.stop())).observe(stage);
  document.addEventListener("visibilitychange", () => (document.hidden ? radar.stop() : radar.start()));
  stage.classList.add("ready");

  if (calm) return;
  gsap.timeline({ scrollTrigger: { trigger: ".hero", start: "top top", end: "bottom bottom", scrub: 0.4 } })
    .to(radar, { dive: 1, duration: 1, ease: "none" }, 0)
    .to(".words", { yPercent: -35, autoAlpha: 0, duration: 0.45, ease: "power1.in" }, 0)
    .fromTo(".above", { y: 40, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.3 }, 0.6)
    .to(".legend", { opacity: 1, duration: 0.3 }, 0.6);
}

// Later sections start when they come near

function near(id: string, start: () => void): void {
  const watcher = new IntersectionObserver(
    ([entry]) => {
      if (!entry!.isIntersecting) return;
      watcher.disconnect();
      start();
    },
    { rootMargin: "300px" },
  );
  watcher.observe(get(id));
}

// Commands

const FROM = "uvx --from git+https://github.com/vinitpatil519/5g-Spec-Radar specradar";
const COMMANDS: Record<string, [string, string]> = {
  "tab-try": [`${FROM} demo`, "The whole agent on a small made-up specification. You review its findings with three keys."],
  "tab-check": [`${FROM} check rules.txt`, "Also takes a .docx, or a version number such as 19.5.0, which it downloads from 3GPP."],
  "tab-claude": [`claude mcp add specradar -- ${FROM} serve`, "Gives any MCP client four tools: read a clause, compare versions, find corrections, follow references."],
  "tab-build": [`${FROM} check docs/protocol.txt`, "Prints file and line like a compiler, and returns 1 if it finds a mistake. That stops your build."],
};

function startCommands(): void {
  const tabs = [...document.querySelectorAll<HTMLButtonElement>("[role=tab]")];
  const choose = (tab: HTMLButtonElement) => {
    const [code, note] = COMMANDS[tab.id]!;
    tabs.forEach((other) => {
      other.setAttribute("aria-selected", String(other === tab));
      other.tabIndex = other === tab ? 0 : -1;
    });
    get("command").setAttribute("aria-labelledby", tab.id);
    get("code").textContent = code;
    get("codenote").textContent = note;
  };
  tabs.forEach((tab, i) => {
    tab.onclick = () => choose(tab);
    tab.onkeydown = ({ key }) => {
      const by = { ArrowRight: 1, ArrowLeft: -1 }[key];
      if (!by) return;
      const next = tabs[(i + by + tabs.length) % tabs.length]!;
      next.focus();
      choose(next);
    };
  });
  choose(tabs[0]!);
}

function copyFrom(button: HTMLElement, text: () => string): void {
  const name = button.textContent;
  button.onclick = async () => {
    await navigator.clipboard.writeText(text());
    button.textContent = "Copied";
    setTimeout(() => (button.textContent = name), 1600);
  };
}

// Human or AI

async function read(as: "human" | "ai"): Promise<void> {
  const ai = as === "ai";
  if (ai && !get("aitext").textContent) get("aitext").textContent = await (await fetch("./llms.txt")).text();
  get("asHuman").setAttribute("aria-pressed", String(!ai));
  get("asAi").setAttribute("aria-pressed", String(ai));
  history.replaceState(null, "", ai ? "#ai" : location.pathname + location.search);
  const panel = get("ai");
  const change = () => {
    document.body.classList.toggle("asai", ai);
    get("human").inert = ai;
    document.querySelector<HTMLElement>(".bar")!.inert = ai;
  };
  if (ai) lenis?.stop();
  else lenis?.start();
  if (calm) {
    panel.hidden = !ai;
    return change();
  }
  panel.hidden = false;
  change();
  const closed = "inset(100% 0% 0% 0%)";
  const opened = "inset(0% 0% 0% 0%)";
  gsap.fromTo(panel, { clipPath: ai ? closed : opened }, {
    clipPath: ai ? opened : closed,
    duration: 0.7,
    ease: "expo.inOut",
    onComplete: () => void (panel.hidden = !ai),
  });
}

splitHeadline();
void document.fonts.ready.then(() => {
  measureHeadline();
  widenHeadings();
});
addEventListener("resize", measureHeadline);
void startRadar();
near("check", openChecker);
startAgent();
startHistory();
startCommands();
copyFrom(get("copy"), () => get("code").textContent ?? "");
copyFrom(get("copyai"), () => get("aitext").textContent ?? "");
get("asHuman").onclick = () => void read("human");
get("asAi").onclick = () => void read("ai");
document.addEventListener("keydown", ({ key }) => {
  if (key === "Escape" && document.body.classList.contains("asai")) void read("human");
});
if (location.hash === "#ai") void read("ai");
