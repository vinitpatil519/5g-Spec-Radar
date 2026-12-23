// One line per mistake over six years. The slider is the day that the agent believes it is.
import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

import { calm, facts, mistakes, reason } from "./facts";

const DAY = 86_400_000;
const chart = document.getElementById("chart")!;
const canvas = document.getElementById("lines") as HTMLCanvasElement;
const slider = document.getElementById("day") as HTMLInputElement;
const today = document.getElementById("today")!;
const readout = document.getElementById("lineread")!;
const first = Date.parse(facts.firstDay);
const last = Date.parse(facts.lastDay);
const rows = [...mistakes].sort((a, b) => a.seen.localeCompare(b.seen) || (a.fixed || "9").localeCompare(b.fixed || "9"));
const context = canvas.getContext("2d")!;
let hovered = -1;

const share = (day: string | number) => ((typeof day === "string" ? Date.parse(day) : day) - first) / (last - first);

function draw(): void {
  const width = chart.clientWidth;
  const height = chart.clientHeight;
  const ratio = Math.min(devicePixelRatio, 2);
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.clearRect(0, 0, width, height);
  const day = Number(slider.value) * DAY + first;
  const now = share(day) * width;
  const gap = height / (rows.length + 1);
  context.lineCap = "round";
  rows.forEach((row, i) => {
    const y = (i + 1) * gap;
    const start = share(row.seen) * width;
    if (start > now + 0.5) return;
    const known = row.fixed !== "" && Date.parse(row.fixed) <= day; // the future is not known yet
    const end = known ? share(row.fixed) * width : now;
    context.strokeStyle = known ? "rgba(125,242,203,.62)" : "rgba(255,138,104,.95)";
    context.lineWidth = i === hovered ? 4 : 1.6;
    context.globalAlpha = hovered >= 0 && i !== hovered ? 0.35 : 1;
    context.beginPath();
    context.moveTo(start, y);
    context.lineTo(Math.max(end, start + 1), y);
    context.stroke();
    if (known) {
      context.fillStyle = "#7df2cb";
      context.beginPath();
      context.arc(end, y, i === hovered ? 4.5 : 2.4, 0, Math.PI * 2);
      context.fill();
    }
  });
  context.globalAlpha = 1;
  chart.style.setProperty("--now", `${now}px`);
  const printed = rows.filter((r) => Date.parse(r.seen) <= day).length;
  const fixed = rows.filter((r) => r.fixed && Date.parse(r.fixed) <= day).length;
  const date = new Date(day).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
  const words = `${date}: ${printed} published so far, ${fixed} fixed`;
  if (today.textContent !== words) today.textContent = words;
}

function hover(event: PointerEvent): void {
  const box = chart.getBoundingClientRect();
  const y = event.clientY - box.top;
  const index = Math.round((y / box.height) * (rows.length + 1)) - 1;
  const row = rows[index];
  const day = Number(slider.value) * DAY + first;
  const visible = row && Date.parse(row.seen) <= day;
  hovered = visible ? index : -1;
  readout.classList.toggle("on", Boolean(visible));
  if (row && visible) {
    const known = row.fixed && Date.parse(row.fixed) <= day;
    readout.querySelector("strong")!.textContent = row.name;
    readout.querySelector(".where")!.textContent = reason(row);
    readout.querySelector(".state")!.textContent = `Clause ${row.clause}, ${known ? `fixed in ${row.fixedIn}` : "not fixed on this day"}`;
    readout.classList.toggle("fixed", Boolean(known));
    const x = Math.min(Math.max(event.clientX - box.left, 130), box.width - 130);
    readout.style.transform = `translate(${x}px, ${y}px)`;
    readout.classList.toggle("below", y < 130);
  }
  draw();
}

export function startHistory(): void {
  slider.min = "0";
  slider.max = String(Math.round((last - first) / DAY));
  slider.value = slider.max;
  const years = document.getElementById("years")!;
  for (let year = 2021; year <= 2026; year++) {
    const label = document.createElement("span");
    label.textContent = String(year);
    label.style.left = `${share(`${year}-01-01`) * 100}%`;
    years.append(label);
  }
  let taken = false;
  slider.addEventListener("input", () => {
    taken = true;
    draw();
  });
  chart.addEventListener("pointermove", hover);
  chart.addEventListener("pointerleave", () => {
    hovered = -1;
    readout.classList.remove("on");
    draw();
  });
  new ResizeObserver(draw).observe(chart);
  if (!calm) {
    slider.value = "0";
    ScrollTrigger.create({
      trigger: chart,
      start: "top 85%",
      end: "top 12%",
      scrub: true,
      onUpdate: ({ progress }) => {
        if (taken) return;
        slider.value = String(Math.round(gsap.parseEase("sine.inOut")(progress) * Number(slider.max)));
        draw();
      },
    });
  }
  draw();
}
