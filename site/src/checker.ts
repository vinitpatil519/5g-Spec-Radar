import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

import example from "./data/example.json";
import { calm } from "./facts";

interface Result {
  row: number;
  clause: string;
  kind: string;
  mark: string;
  fix: string;
  message: string;
}

const get = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const text = get<HTMLTextAreaElement>("text");
const marks = get("marks");
const list = get<HTMLOListElement>("results");
const count = get("count");
const fixAll = get<HTMLButtonElement>("fixall");
const back = get<HTMLButtonElement>("back");
const sweep = get("sweep");
const drop = get("drop");
const file = get<HTMLInputElement>("file");

const touch = matchMedia("(pointer: coarse)").matches; // there a focus on the text opens the keyboard

let worker: Worker | undefined;
let latest = 0;
let ready = false;
let results: Result[] = [];

function ask(request: { text?: string; file?: ArrayBuffer }): Promise<Result[]> {
  if (!worker) {
    worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module", name: document.baseURI });
  }
  const id = ++latest;
  return new Promise((resolve, reject) => {
    const engine = worker!;
    const listen = ({ data }: MessageEvent) => {
      if (data.id !== id) return;
      engine.removeEventListener("message", listen);
      if (data.error) reject(new Error(data.error));
      else resolve(data.found);
      ready = true;
    };
    engine.addEventListener("message", listen);
    engine.addEventListener("error", () => reject(new Error("The engine did not start.")), { once: true });
    engine.postMessage(request.file ? { id, ...request } : { id, text: request.text }, request.file ? [request.file] : []);
  });
}

/** Where a result stands in the text, or null after the visitor changed that line. */
function place(result: Result): [number, number] | null {
  const lines = text.value.split("\n");
  const at = lines[result.row]?.indexOf(result.mark) ?? -1;
  if (at < 0) return null;
  const start = lines.slice(0, result.row).reduce((sum, line) => sum + line.length + 1, 0) + at;
  return [start, start + result.mark.length];
}

function drawMarks(): void {
  marks.replaceChildren();
  let from = 0;
  for (const [index, result] of results.entries()) {
    const spot = place(result);
    if (!spot || spot[0] < from) continue;
    const mark = document.createElement("mark");
    mark.dataset.index = String(index);
    mark.className = result.fix ? "" : "nofix";
    mark.textContent = text.value.slice(...spot);
    marks.append(text.value.slice(from, spot[0]), mark);
    from = spot[1];
  }
  marks.append(text.value.slice(from) + "\n");
  marks.scrollTop = text.scrollTop;
}

function replace(result: Result): void {
  const spot = place(result);
  if (spot) text.setRangeText(result.fix, ...spot, "end");
}

/** Shows a mistake without the keyboard of the phone. */
function point(index: number): void {
  const mark = marks.querySelector<HTMLElement>(`[data-index="${index}"]`);
  if (!mark) return;
  mark.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" });
  if (!calm) gsap.fromTo(mark, { "--mark": 0 }, { "--mark": 1, duration: 0.6, delay: 0.35 });
}

function show(found: Result[]): void {
  results = found;
  drawMarks();
  list.replaceChildren(
    ...found.map((result, index) => {
      const item = document.createElement("li");
      const line = document.createElement("button");
      line.type = "button";
      line.className = "goto";
      line.textContent = result.message;
      line.onclick = () => {
        if (touch) return point(index);
        const spot = place(result);
        text.focus();
        if (spot) text.setSelectionRange(...spot);
      };
      item.append(line);
      if (result.fix) {
        const fix = document.createElement("button");
        fix.type = "button";
        fix.className = "fix";
        fix.textContent = `Use ${result.fix}`;
        fix.onclick = () => {
          replace(result);
          recheck();
          (touch ? count : text).focus({ preventScroll: touch });
        };
        item.append(fix);
      }
      return item;
    }),
  );
  const fixable = found.filter((r) => r.fix).length;
  fixAll.hidden = fixable < 2;
  count.textContent = found.length
    ? `${found.length} ${found.length === 1 ? "mistake" : "mistakes"} found`
    : "Nothing left that plain code can prove";
  if (!calm) gsap.from(list.children, { x: 24, autoAlpha: 0, duration: 0.45, stagger: 0.05, ease: "power3.out" });
}

export async function check(): Promise<void> {
  const typed = text.value;
  try {
    const found = await ask({ text: typed });
    if (typed === text.value && JSON.stringify(found) !== JSON.stringify(results)) show(found);
  } catch (error) {
    if (typed === text.value) fail(error);
  }
}

function fail(error: unknown): void {
  count.textContent = error instanceof Error ? error.message : String(error);
  list.replaceChildren();
}

function recheck(): void {
  if (!ready) count.textContent = "Starting the engine";
  void check();
}

/** The beam of the first screen passes over the text once. The engine starts in the meantime. */
export function open(): void {
  // Phones often pay for their data, so there the engine waits for the first change.
  if (!touch) void check();
  if (calm) return;
  ScrollTrigger.create({ trigger: text, start: "top 70%", once: true, onEnter: () => {
    gsap.fromTo(sweep, { yPercent: -100, autoAlpha: 1 }, { yPercent: 330, duration: 1.5, ease: "power1.inOut", onComplete: () => void gsap.set(sweep, { autoAlpha: 0 }) });
    gsap.from(marks.querySelectorAll("mark"), { "--mark": 0, duration: 0.5, stagger: 0.22, delay: 0.35 });
  } });
}

async function readFile(chosen: File): Promise<void> {
  drop.classList.remove("over");
  if (/\.(txt|md)$/i.test(chosen.name)) {
    text.value = await chosen.text();
    text.readOnly = false;
    back.hidden = false;
    return check();
  }
  if (!/\.(docx|zip)$/i.test(chosen.name)) return fail(new Error(`${chosen.name} is not a .docx, .zip or .txt file.`));
  text.value = `Reading ${chosen.name}`;
  text.readOnly = true;
  back.hidden = false;
  results = [];
  drawMarks();
  list.replaceChildren();
  fixAll.hidden = true;
  drop.classList.add("busy");
  const start = performance.now();
  const clock = setInterval(() => {
    count.textContent = `Reading, ${Math.round((performance.now() - start) / 1000)} seconds`;
  }, 250);
  count.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" });
  try {
    const found = await ask({ file: await chosen.arrayBuffer() });
    if (back.hidden) return; // the visitor went back to the example in the meantime
    const seconds = Math.round((performance.now() - start) / 1000);
    text.value = found.length
      ? found.map((r) => `${r.clause}  ${r.message}`).join("\n")
      : "Nothing found that plain code can prove.";
    results = found.map((r, row) => ({ ...r, row }));
    drawMarks();
    count.textContent = `${found.length} found in ${chosen.name}, after ${seconds} seconds`;
  } catch (error) {
    text.value = "";
    drawMarks();
    fail(new Error(`${chosen.name} could not be read as a Word document.`));
    console.error(error);
  } finally {
    clearInterval(clock);
    drop.classList.remove("busy");
  }
}

function startOver(): void {
  text.value = example.text;
  text.readOnly = false;
  back.hidden = true;
  show(example.found);
}

startOver();
back.onclick = startOver;
let typing = 0;
text.addEventListener("input", () => {
  drawMarks();
  clearTimeout(typing);
  typing = window.setTimeout(recheck, 180);
});
text.addEventListener("scroll", () => (marks.scrollTop = text.scrollTop));
fixAll.onclick = () => {
  // From the end to the start, so that earlier positions stay right.
  [...results].reverse().filter((r) => r.fix).forEach(replace);
  recheck();
};
file.onchange = () => {
  if (file.files?.[0]) void readFile(file.files[0]);
  file.value = "";
};
for (const area of [drop, get("checker")]) {
  area.addEventListener("dragover", (event) => {
    event.preventDefault();
    drop.classList.add("over");
  });
  area.addEventListener("dragleave", () => drop.classList.remove("over"));
  area.addEventListener("drop", (event) => {
    event.preventDefault();
    const dropped = event.dataTransfer?.files[0];
    if (dropped) void readFile(dropped);
  });
}
